"""Orchestrate report generation: gather the whole session, write the humanized
narrative with the engagement's model, render PDF/JSON/SARIF, store each artifact,
and flip the report to ready (or failed)."""

from __future__ import annotations

import asyncio
import json
import posixpath
import re
import shlex

from ...config import settings
from ...cwe import validate_cwe
from ...db import session_scope
from ...repositories import events as events_repo
from ...repositories import files as files_repo
from ...repositories import finding_history as finding_history_repo
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories import ids
from ...repositories import intel as intel_repo
from ...repositories import loot as loot_repo
from ...repositories import notifications as notifications_repo
from ...repositories import provider_credentials as creds_repo
from ...repositories import proxy_entries as proxy_repo
from ...repositories import reports as reports_repo
from ...repositories import runs as runs_repo
from ...repositories import sessions as sessions_repo
from ...repositories import settings as settings_repo
from ...repositories import target_artifacts as target_artifacts_repo
from ...schemas import LlmSettings, ReportSettings
from ...storage import storage
from ..run.plan import open_tasks
from .footholds import open_footholds
from .narrative import BAD_OUTPUT, MODEL_ERROR, NO_MODEL, write_narrative
from .pdf import build_pdf
from .sarif import build_sarif

JSON_SCHEMA_VERSION = 1
SEVERITIES = ("critical", "high", "medium", "low", "info")
MAX_EVIDENCE_IMAGES = 3
MAX_EVIDENCE_IMAGE_BYTES = 8 * 1024 * 1024

_CT = {"pdf": "application/pdf", "json": "application/json", "sarif": "application/sarif+json"}
_EXT = {"pdf": "pdf", "json": "json", "sarif": "sarif.json"}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "report").lower()).strip("-")[:50] or "report"


def select_report_findings(findings) -> list:
    """Findings that belong in a client report: dismissed ones (false positives
    and merged duplicates) are excluded; everything else is kept."""
    return [f for f in findings if f.status != "dismissed"]


def _finding_citation(cwe) -> dict:
    """Ground a finding's CWE against the catalog so the report can show the
    weakness name and flag citations that are not a real, current CWE."""
    v = validate_cwe(cwe)
    return {
        "cwe": v.normalized or (str(cwe) if cwe else None),
        "cweName": v.name,
        "cweValidated": v.valid is True,
    }


def _findings_json(findings) -> list:
    out = []
    for f in findings:
        out.append({
            "id": f.id, "title": f.title, "severity": f.severity, "cvss": f.cvss,
            "cvssVector": getattr(f, "cvss_vector", None),
            "references": list(getattr(f, "references", None) or []),
            **_finding_citation(f.cwe),
            "location": f.location, "status": f.status,
            "retestStatus": getattr(f, "retest_status", None),
            "retestAt": getattr(f, "retest_at", None),
            "description": getattr(f, "description", None),
            "remediation": f.remediation,
            "evidenceRequest": f.evidence_request, "evidenceResponse": f.evidence_response,
        })
    return out


def _finding_counts(findings) -> dict:
    by_severity = dict.fromkeys(SEVERITIES, 0)
    by_status: dict[str, int] = {}
    for f in findings:
        by_severity[f.severity] = by_severity.get(f.severity, 0) + 1
        by_status[f.status] = by_status.get(f.status, 0) + 1
    return {"bySeverity": by_severity, "byStatus": by_status}


def left_on_target_json(rows) -> list:
    return [{"id": a.id, "kind": a.kind, "host": a.host, "location": a.location, "description": a.description,
             "status": a.status, "note": a.note, "recordedAt": a.created_at} for a in rows or []]


def cut_short_runs(runs) -> list:
    return [{"runId": r.id, "name": r.name, "reason": r.failure_reason,
             "notDone": [t.get("title", "") for t in open_tasks(r.plan or [])]}
            for r in runs if r.status == "stopped" and r.failure_reason]


_SOURCE_ROOT = "/src"
_READ_COMMANDS = frozenset({
    "cat", "sed", "nl", "head", "tail", "less", "more", "bat", "awk", "grep", "egrep", "fgrep", "rg", "wc",
})
_SCRIPT_COMMANDS = frozenset({"sed", "awk", "grep", "egrep", "fgrep", "rg"})
_GREP_VALUE_FLAGS = frozenset({
    "-e", "-f", "-A", "-B", "-C", "-m", "-d", "-D", "--include", "--exclude", "--exclude-dir", "--exclude-from",
    "--max-count", "--after-context", "--before-context", "--context", "--directories", "--label",
})
_VALUE_FLAGS = {
    "head": frozenset({"-n", "-c", "--lines", "--bytes"}),
    "tail": frozenset({"-n", "-c", "-s", "--lines", "--bytes", "--pid", "--sleep-interval"}),
    "nl": frozenset({"-b", "-d", "-f", "-h", "-i", "-l", "-n", "-s", "-v", "-w"}),
    "sed": frozenset({"-e", "-f", "-l", "--expression", "--line-length"}),
    "awk": frozenset({"-F", "-v", "-f", "--field-separator", "--assign"}),
    "grep": _GREP_VALUE_FLAGS,
    "egrep": _GREP_VALUE_FLAGS,
    "fgrep": _GREP_VALUE_FLAGS,
    "rg": frozenset({
        "-e", "-f", "-A", "-B", "-C", "-m", "-g", "-t", "-T", "-d", "-j", "-M", "-r", "-E",
        "--glob", "--iglob", "--type", "--type-not", "--type-add", "--max-count", "--max-depth", "--max-columns",
        "--max-filesize", "--after-context", "--before-context", "--context", "--color", "--colors", "--sort",
        "--sortr", "--threads", "--replace", "--encoding", "--engine", "--ignore-file",
    }),
}
_KNOWN_FILENAMES = frozenset({
    "dockerfile", "makefile", "procfile", "jenkinsfile", "rakefile", "gemfile", "vagrantfile",
    ".env", ".gitignore", ".htaccess",
})
_HOME = "/root"
_HEREDOC = re.compile(r"(?ms)<<-?[ \t]*(['\"]?)([\w.-]+)\1([^\n]*)\n(?:.*?\n)??[ \t]*\2[ \t]*$")
_SHELL_TOKEN = re.compile(r"""
    (?P<skip>[ \t\r]+|\#[^\n]*)
    |(?P<heredoc><<(?!<))
    |(?P<redirect>&>>?|\d*(?:<<<|<>|>>|>\||[<>]&?))
    |(?P<separator>[;&|()\n]+)
    |(?P<word>(?:\\.|'[^']*'|"(?:[^"\\]|\\.)*"|[^\s;&|()<>'"\\])+)
""", re.VERBOSE | re.DOTALL)


_QUOTED = re.compile(r"""\\.|'[^']*'|"(?:[^"\\]|\\.)*\"""", re.DOTALL)
_BRACKET_GLOB = re.compile(r"\[[^\]]+\]")


def _shell_words(raw: str) -> list[str]:
    """The word without its quotes, or `*` when it holds an unquoted bracket glob."""
    if _BRACKET_GLOB.search(_QUOTED.sub("x", raw)):
        return ["*"]
    return shlex.split(raw)


def _split_shell_segments(command: str) -> list[tuple[list[str], str | None]]:
    """The words of each simple command and the file it reads as standard input."""
    text = _HEREDOC.sub(r"\3", command).replace("\\\n", "")
    segments: list[tuple[list[str], str | None]] = [([], None)]
    redirect = None
    pos = 0
    while pos < len(text):
        token = _SHELL_TOKEN.match(text, pos)
        if token is None:
            return []
        pos = token.end()
        if token.lastgroup == "heredoc":
            break
        if token.lastgroup == "redirect":
            redirect = token.group()
        elif token.lastgroup == "separator":
            segments.append(([], None))
            redirect = None
        elif token.lastgroup == "word":
            words, stdin = segments[-1]
            if redirect is None:
                words.extend(_shell_words(token.group()))
            elif redirect in ("<", "0<"):
                segments[-1] = (words, "".join(_shell_words(token.group())))
            elif redirect in ("<<<", "0<<<", "<&", "0<&", "<>", "0<>"):
                segments[-1] = (words, None)
            redirect = None
    return [(words, stdin) for words, stdin in segments if words]


def _normalize_src_file(token: str, cwd: str) -> str | None:
    if not token or token.endswith("/"):
        return None
    if re.match(r"^[a-z]+://", token, re.I):
        return None
    joined = posixpath.join(cwd, token)
    if any(ch in joined for ch in ("*", "?", "$")):
        return None
    norm = posixpath.normpath(joined)
    if norm == _SOURCE_ROOT or not norm.startswith(_SOURCE_ROOT + "/"):
        return None
    rel = norm[len(_SOURCE_ROOT) + 1:]
    parts = rel.split("/")
    if not rel or ".git" in parts or ".." in parts:
        return None
    base = parts[-1]
    if base.lower() not in _KNOWN_FILENAMES and "." not in base[1:]:
        return None
    return rel


def reviewed_files(events) -> list[str]:
    """Source files named in the recorded read commands of a code review session."""
    found: set[str] = set()
    for ev in events or []:
        if getattr(ev, "type", None) != "tool":
            continue
        text = (getattr(ev, "text", None) or "").strip()
        if not text.startswith("$ "):
            continue
        cwd = _HOME
        for seg, stdin in _split_shell_segments(text[2:]):
            cmd = posixpath.basename(seg[0])
            if cmd == "cd":
                target = next((arg for arg in seg[1:] if arg != "--"), "~")
                known = not target.startswith(("~", "-")) and "$" not in target
                cwd = posixpath.normpath(posixpath.join(cwd, target)) if known else _HOME
                continue
            if cmd not in _READ_COMMANDS:
                continue
            value_flags = _VALUE_FLAGS.get(cmd, frozenset())
            takes_script = cmd in _SCRIPT_COMMANDS
            has_expr = not takes_script
            end_opts = False
            operands: list[str] = []
            i = 1
            while i < len(seg):
                tok = seg[i]
                i += 1
                if not end_opts and tok == "--":
                    end_opts = True
                    continue
                if not end_opts and tok.startswith("-") and tok != "-":
                    if takes_script and tok in ("-e", "-f", "--regexp", "--file", "--expression"):
                        has_expr = True
                        i += 1
                    elif takes_script and tok.startswith(("-e", "-f", "--regexp=", "--file=", "--expression=")):
                        has_expr = True
                    elif tok in value_flags:
                        i += 1
                    continue
                if not has_expr:
                    has_expr = True
                    continue
                operands.append(tok)
            if stdin and (not operands or "-" in operands):
                operands.append(stdin)
            found.update(rel for tok in operands if (rel := _normalize_src_file(tok, cwd)))
    return sorted(found)


_FALLBACK_NOTICE = {
    NO_MODEL: ("no model with a working API key is set up for this session",
               "Add a key in Settings, then generate the report again."),
    BAD_OUTPUT: ("the model's answer could not be used, even after a second try",
                 "Generate the report again, or pick another model in Session settings first."),
    MODEL_ERROR: ("the call to the model failed",
                  "Fix the problem or pick another model in Session settings, then generate the report again."),
}


def report_ready_body(title: str | None, narrative: dict) -> str:
    if not narrative.get("fallback"):
        return f"{title} is ready to download." if title else "A report is ready."
    cause, advice = _FALLBACK_NOTICE[narrative["fallback_reason"]]
    if detail := narrative.get("fallback_detail"):
        cause += f" ({detail.rstrip('.')})"
    return (f"{title or 'A report'} is ready, but its summary and advice are standard text because {cause}. "
            f"{advice}")


def build_json_export(*, report_ref, title, kind, generated_at, session, findings, hosts, loot,
                      intel_entities, narrative, left_on_target=None, cut_short=None,
                      files_reviewed=None) -> dict:
    return {
        "schemaVersion": JSON_SCHEMA_VERSION,
        "reportId": report_ref, "title": title, "kind": kind, "generatedAt": generated_at,
        "client": session.client, "engagement": session.name,
        "scope": session.scope or [], "targets": session.targets or [],
        "counts": {"findings": len(findings), "hosts": len(hosts), "loot": len(loot),
                   "intel": len(intel_entities), **_finding_counts(findings)},
        "narrative": {k: v for k, v in narrative.items() if k not in ("fallback_reason", "fallback_detail")},
        "findings": _findings_json(findings),
        "hosts": [{"host": h.host, "ip": h.ip, "ports": h.ports or [], "tech": h.tech or []} for h in hosts],
        "loot": [{"kind": x.kind, "label": x.label, "source": x.source} for x in loot],
        "intel": [{"type": e.type, "value": e.value, "label": e.label, "source": e.source}
                  for e in intel_entities],
        "leftOnTarget": left_on_target_json(left_on_target),
        "cutShortRuns": cut_short or [],
        "filesReviewed": list(files_reviewed or []),
    }


def select_evidence_images(files) -> list:
    """Image files bound to a finding that are small enough to embed, newest first, capped."""
    out = []
    for f in files:
        if not (f.content_type or "").lower().startswith("image/"):
            continue
        if (f.size or 0) > MAX_EVIDENCE_IMAGE_BYTES:
            continue
        out.append(f)
        if len(out) >= MAX_EVIDENCE_IMAGES:
            break
    return out


async def _load_evidence_images(image_files: dict) -> dict:
    images: dict[str, list] = {}
    for finding_id, files in image_files.items():
        for f in files:
            try:
                data = await storage.get_bytes(f.bucket, f.object_key)
            except Exception:
                continue
            if data and len(data) <= MAX_EVIDENCE_IMAGE_BYTES:
                images.setdefault(finding_id, []).append((f.filename, data))
    return images


async def generate_report(report_id: str) -> None:
    report = None
    try:
        async with session_scope() as s:
            report = await reports_repo.get(s, report_id)
            if report is None:
                return
            session = await sessions_repo.get(s, report.session_id)
            findings = select_report_findings(await findings_repo.list_for_session(s, report.session_id))
            operator_fields = await finding_history_repo.operator_fields_by_finding(s, report.session_id)
            evidence_map = {}
            image_files = {}
            for f in findings:
                evidence_map[f.id] = await proxy_repo.for_finding(s, f.id)
                image_files[f.id] = select_evidence_images(
                    await files_repo.list_for_finding(s, report.session_id, f.id))
            hosts = await hosts_repo.list_for_session(s, report.session_id)
            loot = await loot_repo.list_for_session(s, report.session_id)
            intel_entities, _ = await intel_repo.list_for_session(s, report.session_id)
            left_on_target = [*await open_footholds(s, report.session_id),
                              *await target_artifacts_repo.outstanding(s, report.session_id)]
            cut_short = cut_short_runs(await runs_repo.list_for_session(s, report.session_id))
            kind = session.kind or "network"
            files_reviewed = (
                reviewed_files(await events_repo.list_for_session(s, report.session_id, type="tool"))
                if kind == "code" else []
            )
            cfg = await settings_repo.get(s)
            base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
            brand = ReportSettings(**cfg.report) if cfg.report else ReportSettings()
            provider = session.provider or base.provider
            model = session.model or base.model
            from ..llm import LlmClient, has_usable_credentials, resolve_provider_credentials
            stored_key, stored_base = await creds_repo.get_secret(s, provider)
            api_key, api_base = resolve_provider_credentials(
                provider, stored_key, stored_base, base, inherit_same_provider_base=True,
            )
            formats = report.formats or ["pdf", "json", "sarif"]
            title = report.title
            sid = report.session_id

        llm = None
        if has_usable_credentials(provider, api_key, api_base):
            llm = LlmClient(LlmSettings(provider=provider, model=model, api_key=api_key,
                                        api_base=api_base,
                                        reasoning_effort=base.reasoning_effort))

        narrative = await write_narrative(llm, session, findings, hosts, loot, operator_fields=operator_fields,
                                          left_on_target=left_on_target)
        evidence_images = await _load_evidence_images(image_files) if "pdf" in formats else {}
        generated_at = ids.now_iso()
        report_ref = "RC-" + report_id.replace("rep-", "")[:8].upper()

        artifacts: dict[str, str] = {}
        for fmt in formats:
            if fmt == "pdf":
                ctx = {
                    "title": title, "company": brand.company_name, "classification": brand.classification,
                    "contact": brand.contact, "logo_data_url": brand.logo_data_url,
                    "report_id": report_ref, "generated_at": generated_at, "session": session,
                    "findings": findings, "hosts": hosts, "loot": loot, "narrative": narrative,
                    "kind": kind, "intel": intel_entities, "evidence_map": evidence_map,
                    "evidence_images": evidence_images, "left_on_target": left_on_target,
                    "cut_short": cut_short, "operator_fields": operator_fields,
                    "files_reviewed": files_reviewed,
                }
                data = await asyncio.to_thread(build_pdf, ctx)
            elif fmt == "json":
                data = json.dumps(build_json_export(
                    report_ref=report_ref, title=title, kind=kind, generated_at=generated_at,
                    session=session, findings=findings, hosts=hosts, loot=loot,
                    intel_entities=intel_entities, narrative=narrative, left_on_target=left_on_target,
                    cut_short=cut_short, files_reviewed=files_reviewed,
                ), indent=2).encode()
            elif fmt == "sarif":
                data = json.dumps(build_sarif(findings), indent=2).encode()
            else:
                continue
            key = f"{sid}/{ids.new_id('f')}/{_slug(title)}.{_EXT[fmt]}"
            await storage.put(settings.bucket_reports, key, data, _CT[fmt])
            async with session_scope() as s:
                kept = await reports_repo.get(s, report_id, lock=True) is not None
                if kept:
                    row = await files_repo.create(s, {
                        "session_id": sid, "bucket": settings.bucket_reports, "object_key": key,
                        "filename": f"{_slug(title)}.{_EXT[fmt]}", "kind": "report",
                        "content_type": _CT[fmt], "size": len(data), "visibility": "private",
                        "source": "report-generator",
                    })
                    artifacts[fmt] = row.id
                    await reports_repo.update(s, report_id, {"artifacts": dict(artifacts)})
            if not kept:
                await storage.delete(settings.bucket_reports, key)
                return

        async with session_scope() as s:
            done = await reports_repo.update(s, report_id, {
                "status": "ready", "artifacts": artifacts,
                "file_id": artifacts.get("pdf"), "summary": narrative.get("executive_summary"),
                "error": None,
            })
            if done is None:
                return
            await notifications_repo.notify(
                s,
                kind="report_ready",
                title="Report ready",
                body=report_ready_body(title, narrative),
                link=f"reports?session={sid}&report={report_id}",
            )
    except Exception as exc:
        async with session_scope() as s:
            await reports_repo.update(s, report_id, {"status": "failed", "error": str(exc)[:500]})
            await notifications_repo.notify(
                s,
                kind="report_failed",
                title="Report generation failed",
                body=f"{report.title if report else 'A report'} could not be generated: {str(exc)[:160]}",
                link=f"reports?session={report.session_id}&report={report_id}" if report else "reports",
            )
        raise
