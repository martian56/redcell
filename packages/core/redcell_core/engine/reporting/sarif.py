"""Map findings to SARIF 2.1.0 for CI and security tooling."""

from __future__ import annotations

import hashlib
import os
import re
from urllib.parse import quote, urlsplit

from ...cwe import normalize_cwe_id, validate_cwe

_LEVEL = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note"}
_LEVEL_ORDER = ("note", "warning", "error")

_PATH = re.compile(
    r"""(?<![^\s,;('"`<=\[])(?:[A-Za-z]:[\\/])?(?:[^\s,;:()'"`<>|#=]|\([\w.-]+\)(?=[\\/]))+"""
)
_WEB_LINK = re.compile(r"https?://\S+", re.I)
_URL = re.compile(r"(?<![^\s,;(])(?:[a-z][\w+.-]*://\S+|\S+\?\S+)", re.I)
_SPAN = r"L?(?P<line>\d+)(?!\d)(?:\s*[-\u2013]\s*L?(?P<end>\d+))?"
_LINE_MARK = (
    r"(?::\s*|#|[\s,]*(?:\(\s*)?(?:at\s+|on\s+)?(?=lines?\b))(?:lines?\s*(?::\s*)?)?" + _SPAN + r"(?::(?P<col>\d+))?")
_FIRST_SPAN = re.compile(_LINE_MARK, re.I)
_NEXT_SPAN = re.compile(
    r"(?:\s*\([^()]*\))?\s*(?:[,;&]\s*(?:and\s+)?|and\s+)(?:lines?\s+)?" + _SPAN + r"(?=\s*(?:$|[,;&()]|and\b))", re.I)
_DRIVE = re.compile(r"^[A-Za-z]:/")
_SOURCE_ROOT = "/src/"
_CONFIG_EXT = {
    "json", "xml", "yml", "yaml", "toml", "ini", "cfg", "conf", "tf", "gradle", "properties", "plist", "dockerfile",
}
_DOMAIN_EXT = {"sh", "rs", "pl", "cc"}
_SOURCE_EXT = {
    "py", "js", "jsx", "ts", "tsx", "mjs", "cjs", "java", "kt", "kts", "scala", "go", "rb", "php",
    "c", "h", "cc", "cpp", "cxx", "hpp", "cs", "rs", "swift", "m", "mm", "dart", "lua", "pl", "sh",
    "bash", "ps1", "sql", "html", "htm", "vue", "svelte", "xml", "json", "yml", "yaml", "toml", "ini",
    "cfg", "conf", "tf", "gradle", "properties", "ex", "exs", "erl", "hs", "clj", "smali", "plist",
    "env", "dockerfile", "jsp", "aspx", "cshtml", "twig", "erb",
}

_PATH_START = re.compile(r"""^|(?:[,;\r\n]|\s(?:&|and|or)\s)\s*[`'"]?|(?<![^\s(\[])[`'"]""", re.I)
_SPACED_PATH = re.compile(
    r"""(?:[A-Za-z]:[\\/]|[\w.-]+[\\/]|/src/)(?:[^:,;()'"`#\r\n]|\([\w.-]+\)(?=[\\/])){0,400}?\.\w+\b"""
    + r"""(?=[`'"]|\.?\s*(?:$|[,;\r\n]|(?<=\s)(?:&|and|or)\s)|""" + _LINE_MARK + ")", re.I)
_PROSE = re.compile(
    r"\s(?:and|or|in|at|by|via|from|to|see|lines?)\s|\.(?:" + "|".join(sorted(_SOURCE_EXT)) + r")\s+[^\s\\/]+(?:\s|$)",
    re.I)


def rule_id_for(f) -> str:
    """Stable rule id: the normalized CWE when present, else a hash of the title."""
    cwe = normalize_cwe_id(f.cwe)
    if cwe:
        return cwe
    title = re.sub(r"\s+", " ", (f.title or "").strip().lower())
    return "RC-" + hashlib.sha1(title.encode()).hexdigest()[:10]


def _file_uri(path: str, has_line: bool, whole: bool) -> str | None:
    path = path.replace("\\", "/")
    in_source = path.startswith(_SOURCE_ROOT)
    if in_source:
        path = path[len(_SOURCE_ROOT):]
    while path.startswith("./"):
        path = path[2:]
    if path.startswith("[") and "]" not in path:
        path = path[1:]
    parts = path.split("/")
    name = parts[-1]
    if not name or ".." in parts or "*" in path:
        return None
    ext = name.rsplit(".", 1)[-1].lower()
    known = ext in _SOURCE_EXT
    absolute = path.startswith("/") or bool(_DRIVE.match(path))
    if has_line:
        if not known and not in_source and (absolute or not whole or len(parts) == 1 or "." in parts[0]):
            return None
    elif not known or absolute:
        return None
    elif not in_source and len(parts) > 1:
        if "." in parts[0].lstrip("."):
            return None
    elif not in_source and ext not in _CONFIG_EXT and (not whole or ext in _DOMAIN_EXT):
        return None
    if absolute:
        return "file:///" + quote(path.lstrip("/"), safe="/:@+$~!")
    return quote(path, safe="/@+$~!")


def code_places(location: str | None) -> list[tuple[str, dict]]:
    text = _URL.sub(" ", location or "").strip()
    places: list[tuple[str, dict]] = []
    starts = {m.end() for m in _PATH_START.finditer(text)}
    pos = 0
    while pos < len(text):
        path = _PATH.search(text, pos)
        if not path:
            break
        if path.start() in starts:
            spaced = _SPACED_PATH.match(text, path.start())
            if spaced and not _PROSE.search(spaced.group()):
                path = spaced
        pos = path.end()
        raw = path.group().rstrip(".")
        spans = []
        span = _FIRST_SPAN.match(text, pos)
        first = span
        while span:
            spans.append(span)
            pos = span.end()
            span = _NEXT_SPAN.match(text, pos)
        whole = path.start() == 0 and pos == len(text)
        uri = _file_uri(raw, bool(first), whole)
        if uri is None:
            continue
        for span in spans:
            line, end = int(span["line"]), int(span["end"] or 0)
            if line < 1:
                continue
            region = {"startLine": line}
            if end > line:
                region["endLine"] = end
            if span is first and int(span["col"] or 0) >= 1:
                region["startColumn"] = int(span["col"])
            if (uri, region) not in places:
                places.append((uri, region))
        if not spans:
            places.append((uri, {}))
    lined = {uri for uri, region in places if region}
    return [p for i, p in enumerate(places) if p[1] or (p[0] not in lined and p not in places[:i])]


def _locations(location: str | None) -> list[dict]:
    text = (location or "").strip()
    out = []
    for uri, region in code_places(text):
        physical: dict = {"artifactLocation": {"uri": uri}}
        if region:
            physical["region"] = region
        out.append({"physicalLocation": physical})
    if out or not text:
        return out
    return [{"message": {"text": text}}]


def _is_web_link(reference: str) -> bool:
    if not _WEB_LINK.fullmatch(reference):
        return False
    try:
        return bool(urlsplit(reference).hostname)
    except ValueError:
        return False


def build_sarif(findings) -> dict:
    rules: dict[str, dict] = {}
    results = []
    for f in findings:
        rule_id = rule_id_for(f)
        level = _LEVEL.get(f.severity, "warning")
        vector = getattr(f, "cvss_vector", None) or None
        references = list(getattr(f, "references", None) or [])
        description = (getattr(f, "description", None) or "").strip() or None
        retest_status = getattr(f, "retest_status", None) or None
        retest_at = getattr(f, "retest_at", None) or None
        if rule_id not in rules:
            cwe_name = validate_cwe(f.cwe).name if rule_id.startswith("CWE-") else None
            rules[rule_id] = {
                "id": rule_id,
                "name": (cwe_name or f.title or rule_id)[:120],
                "shortDescription": {"text": cwe_name or f.title},
                "defaultConfiguration": {"level": level},
                "properties": {"security-severity": str(f.cvss or 0.0), "cwe": normalize_cwe_id(f.cwe) or ""},
            }
            if cwe_name:
                rules[rule_id]["helpUri"] = f"https://cwe.mitre.org/data/definitions/{rule_id[4:]}.html"
        rule = rules[rule_id]
        if (f.cvss or 0.0) > float(rule["properties"]["security-severity"]):
            rule["properties"]["security-severity"] = str(f.cvss)
        config = rule["defaultConfiguration"]
        config["level"] = max(config["level"], level, key=_LEVEL_ORDER.index)
        if references:
            link = next((r for r in references if _is_web_link(r)), None)
            if link:
                rule.setdefault("helpUri", link)
            known = rule["properties"].setdefault("references", [])
            for ref in references:
                if ref not in known and len(known) < 10:
                    known.append(ref)
        props = {"severity": f.severity, "cvss": f.cvss, "status": f.status,
                 "cwe": f.cwe or "", "findingId": f.id, "location": f.location or ""}
        if vector:
            props["cvssVector"] = vector
        if references:
            props["references"] = references
        if description:
            props["description"] = description
        if retest_status:
            props["retestStatus"] = retest_status
            if f.status == "fixed" and retest_status == "reproducible":
                props["retestConflict"] = True
        if retest_at:
            props["retestAt"] = retest_at
        result: dict = {
            "ruleId": rule_id,
            "level": level,
            "message": {"text": f"{f.title} ({f.severity}, CVSS {f.cvss})"},
            "locations": _locations(f.location),
            "properties": props,
            "suppressions": [],
        }
        if f.status == "fixed" and retest_status != "reproducible":
            result["kind"] = "pass"
            result["level"] = "none"
        elif f.status == "accepted_risk":
            result["suppressions"] = [{"kind": "external", "status": "accepted"}]
        results.append(result)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "REDCELL",
                "version": os.environ.get("REDCELL_VERSION") or "dev",
                "informationUri": "https://redcell.local",
                "rules": list(rules.values()),
            }},
            "results": results,
        }],
    }
