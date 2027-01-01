"""Web-tool command builders and output parsers: nuclei (-> findings with CVSS)
and ffuf/gobuster directory-vhost discovery (-> structured paths). Pure and
unit-testable; the runner runs the commands and records or returns the results."""

from __future__ import annotations

import json
import re
import secrets
import shlex
from typing import Any
from urllib.parse import urlparse

from ..repositories.findings import normalize_references

DEFAULT_WORDLIST = "/usr/share/wordlists/dirb/common.txt"
_MATCH_CODES = "200,204,301,302,307,401,403,405"


# ---- nuclei -> findings ----

def build_nuclei_command(target: str, severity: str | None = None, tags: str | None = None) -> str:
    parts = ["nuclei", "-u", target, "-jsonl", "-silent", "-nc"]
    if severity:
        parts += ["-severity", severity]
    if tags:
        parts += ["-tags", tags]
    return " ".join(shlex.quote(p) for p in parts)


def _shortened(text: str, limit: int) -> str:
    text = text.replace("\x00", "").strip()
    return text if len(text) <= limit else f"{text[:limit]}\n[shortened, {len(text) - limit} more characters]"


def _nuclei_evidence(obj: dict[str, Any]) -> str:
    """What the match is based on: the template, the extracted values, the request and the start of the response."""
    parts = []
    if obj.get("template-id"):
        parts.append(f"Flagged by nuclei template `{obj['template-id']}`.")
    extracted = obj.get("extracted-results") or []
    if isinstance(extracted, list):
        extracted = "\n".join(str(value) for value in extracted)
    for label, value, limit in (("Extracted", extracted, 500), ("Request", obj.get("request"), 1500),
                                ("Response", obj.get("response"), 3000)):
        if text := _shortened(str(value or ""), limit):
            parts.append(f"{label}:\n{text}")
    return "\n\n".join(parts)


def parse_nuclei_jsonl(output: str, target: str = "") -> list[dict[str, Any]]:
    """One JSON object per line. Map each to a finding dict for _record_finding."""
    findings: list[dict[str, Any]] = []
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        info = obj.get("info") or {}
        classification = info.get("classification") or {}
        cwe_ids = classification.get("cwe-id") or []
        title = info.get("name") or obj.get("template-id") or "nuclei finding"
        matcher = obj.get("matcher-name")
        finding = {
            "title": f"{title} ({matcher})" if matcher else title,
            "severity": (info.get("severity") or "info").lower(),
            "location": obj.get("matched-at") or obj.get("host") or target,
            "cwe": (cwe_ids[0].upper() if cwe_ids else "").replace("CWE-CWE-", "CWE-"),
            "status": "candidate",
        }
        score = classification.get("cvss-score")
        if isinstance(score, (int, float)) and score > 0:
            finding["cvss"] = float(score)
        vector = classification.get("cvss-metrics")
        if isinstance(vector, str) and vector.strip():
            finding["cvss_vector"] = vector.strip()
        references = normalize_references(info.get("reference"))
        if references:
            finding["references"] = references
        remediation = str(info.get("remediation") or "").strip()
        if remediation:
            finding["remediation"] = remediation
        evidence = _nuclei_evidence(obj)
        if evidence:
            finding["evidence"] = evidence
        findings.append(finding)
    return findings


# ---- ffuf / gobuster -> discovered paths ----

def build_ffuf_command(url: str, wordlist: str | None = None, vhost: bool = False) -> str:
    """ffuf writing a JSON report to a temp file of its own, then cat it, so parsing gets clean
    JSON without ffuf's progress noise on stdout. A failed scan prints its log instead and keeps its exit code."""
    wl = wordlist or DEFAULT_WORDLIST
    base_path = f"/tmp/rc-ffuf-{secrets.token_hex(8)}"
    out, log = f"{base_path}.json", f"{base_path}.log"
    if vhost:
        base = url.rstrip("/")
        has_scheme = re.match(r"[a-z][a-z0-9+.-]*://", base, re.IGNORECASE)
        host = urlparse(base if has_scheme else f"//{base}").netloc.rsplit("@", 1)[-1]
        target = ["-u", base, "-H", f"Host: FUZZ.{host}"]
    else:
        target = ["-u", url.rstrip("/") + "/FUZZ"]
    parts = ["ffuf", *target, "-w", wl, "-mc", _MATCH_CODES, "-of", "json", "-o", out, "-s"]
    cmd = " ".join(shlex.quote(p) for p in parts)
    return (f"({cmd} >{log} 2>&1; code=$?; if [ $code -eq 0 ]; then cat {out} || code=1; else tail -c 2000 {log}; fi; "
            f"rm -f {out} {log}; exit $code)")


def _ffuf_report(output: str) -> dict[str, Any] | None:
    text = output.strip()
    start = text.find("{")
    if start < 0:
        return None
    try:
        doc = json.loads(text[start:])
    except json.JSONDecodeError:
        return None
    return doc if "results" in doc else None


def has_ffuf_report(output: str) -> bool:
    return _ffuf_report(output) is not None


def parse_ffuf_json(output: str, vhost: bool = False) -> list[dict[str, Any]]:
    """ffuf JSON report: {results: [{url, status, length, ...}]}. In vhost mode every hit has the same URL, so the
    host name that was tried is kept too."""
    out: list[dict[str, Any]] = []
    for r in (_ffuf_report(output) or {}).get("results") or []:
        hit = {
            "url": r.get("url", ""),
            "status": r.get("status", 0),
            "length": r.get("length", 0),
        }
        out.append({"host": r.get("host", ""), **hit} if vhost else hit)
    return out


def parse_gobuster_text(output: str) -> list[dict[str, Any]]:
    """gobuster dir text lines like `/admin (Status: 301) [Size: 178]`."""
    out: list[dict[str, Any]] = []
    for line in output.splitlines():
        m = re.match(r"\s*(\S+)\s+\(Status:\s*(\d+)\)(?:\s*\[Size:\s*(\d+)\])?", line)
        if m:
            out.append({"path": m.group(1), "status": int(m.group(2)),
                        "length": int(m.group(3) or 0)})
    return out
