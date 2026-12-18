"""Orchestrate report generation: gather the whole session, write the humanized
narrative with the engagement's model, render PDF/JSON/SARIF, store each artifact,
and flip the report to ready (or failed)."""

from __future__ import annotations

import asyncio
import json
import re

from ...config import settings
from ...cwe import validate_cwe
from ...db import session_scope
from ...repositories import files as files_repo
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories import ids
from ...repositories import intel as intel_repo
from ...repositories import loot as loot_repo
from ...repositories import notifications as notifications_repo
from ...repositories import provider_credentials as creds_repo
from ...repositories import proxy_entries as proxy_repo
from ...repositories import reports as reports_repo
from ...repositories import sessions as sessions_repo
from ...repositories import settings as settings_repo
from ...schemas import LlmSettings, ReportSettings
from ...storage import storage
from .narrative import write_narrative
from .pdf import build_pdf
from .sarif import build_sarif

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
            **_finding_citation(f.cwe),
            "location": f.location, "status": f.status, "remediation": f.remediation,
            "evidenceRequest": f.evidence_request, "evidenceResponse": f.evidence_response,
        })
    return out


async def generate_report(report_id: str) -> None:
    report = None
    try:
        async with session_scope() as s:
            report = await reports_repo.get(s, report_id)
            if report is None:
                return
            session = await sessions_repo.get(s, report.session_id)
            findings = select_report_findings(await findings_repo.list_for_session(s, report.session_id))
            evidence_map = {}
            for f in findings:
                evidence_map[f.id] = await proxy_repo.for_finding(s, f.id)
            hosts = await hosts_repo.list_for_session(s, report.session_id)
            loot = await loot_repo.list_for_session(s, report.session_id)
            intel_entities, _ = await intel_repo.list_for_session(s, report.session_id)
            kind = session.kind or "network"
            cfg = await settings_repo.get(s)
            base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
            brand = ReportSettings(**cfg.report) if cfg.report else ReportSettings()
            provider = session.provider or base.provider
            model = session.model or base.model
            api_key, api_base = await creds_repo.get_secret(s, provider)
            if not api_key and provider == base.provider:
                api_key, api_base = base.api_key, base.api_base
            formats = report.formats or ["pdf", "json", "sarif"]
            title = report.title
            sid = report.session_id

        llm = None
        if api_key:
            from ..llm import LlmClient
            llm = LlmClient(LlmSettings(provider=provider, model=model, api_key=api_key,
                                        api_base=api_base or base.api_base,
                                        reasoning_effort=base.reasoning_effort))

        narrative = await write_narrative(llm, session, findings, hosts, loot)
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
                }
                data = await asyncio.to_thread(build_pdf, ctx)
            elif fmt == "json":
                data = json.dumps({
                    "reportId": report_ref, "title": title, "kind": kind, "generatedAt": generated_at,
                    "client": session.client, "engagement": session.name,
                    "scope": session.scope or [], "targets": session.targets or [],
                    "counts": {"findings": len(findings), "hosts": len(hosts), "loot": len(loot),
                               "intel": len(intel_entities)},
                    "narrative": narrative, "findings": _findings_json(findings),
                    "hosts": [{"host": h.host, "ip": h.ip, "tech": h.tech or []} for h in hosts],
                    "loot": [{"kind": x.kind, "label": x.label, "source": x.source} for x in loot],
                    "intel": [{"type": e.type, "value": e.value, "label": e.label, "source": e.source}
                              for e in intel_entities],
                }, indent=2).encode()
            elif fmt == "sarif":
                data = json.dumps(build_sarif(findings), indent=2).encode()
            else:
                continue
            key = f"{sid}/{ids.new_id('f')}/{_slug(title)}.{_EXT[fmt]}"
            await storage.put(settings.bucket_reports, key, data, _CT[fmt])
            async with session_scope() as s:
                row = await files_repo.create(s, {
                    "session_id": sid, "bucket": settings.bucket_reports, "object_key": key,
                    "filename": f"{_slug(title)}.{_EXT[fmt]}", "kind": "report",
                    "content_type": _CT[fmt], "size": len(data), "visibility": "private",
                    "source": "report-generator",
                })
                artifacts[fmt] = row.id

        async with session_scope() as s:
            await reports_repo.update(s, report_id, {
                "status": "ready", "artifacts": artifacts,
                "file_id": artifacts.get("pdf"), "summary": narrative.get("executive_summary"),
                "error": None,
            })
            await notifications_repo.notify(
                s,
                kind="report_ready",
                title="Report ready",
                body=f"{title} is ready to download." if title else "A report is ready.",
                link="reports",
            )
    except Exception as exc:
        async with session_scope() as s:
            await reports_repo.update(s, report_id, {"status": "failed", "error": str(exc)[:500]})
            await notifications_repo.notify(
                s,
                kind="report_failed",
                title="Report generation failed",
                body=f"{report.title if report else 'A report'} could not be generated: {str(exc)[:160]}",
                link="reports",
            )
        raise
