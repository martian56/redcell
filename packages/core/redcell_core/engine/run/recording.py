"""Recording helpers: findings, loot, hosts, intel entities and captured traffic."""

from __future__ import annotations

import json
from typing import Any

from ...db import session_scope
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories import intel as intel_repo
from ...repositories import loot as loot_repo
from ...repositories import notifications as notifications_repo
from ...repositories import proxy_entries as proxy_repo
from .decisions import _current_decision
from .support import resolve_cvss as _resolve_cvss


class RecordingMixin:
    async def _record_finding(self, args: dict[str, Any]) -> dict[str, Any]:
        title = args.get("title", "finding")
        loc = args.get("location", "")
        async with session_scope() as s:
            # Idempotent: a resumed step must not double-record the same finding.
            if await findings_repo.exists(s, self.session_id, title, loc):
                return {"recorded": False, "duplicate": True}
            dup = await findings_repo.find_open_duplicate(s, self.session_id, loc, args.get("cwe"))
            if dup is not None:
                dup.title = title
                dup.severity = findings_repo.max_severity(dup.severity, args.get("severity", "info"))
                cvss = _resolve_cvss(args)
                if cvss is not None:
                    dup.cvss = cvss
                if args.get("remediation"):
                    dup.remediation = args["remediation"]
                if args.get("cvss_vector"):
                    dup.cvss_vector = str(args["cvss_vector"]).strip() or dup.cvss_vector
                if args.get("references"):
                    dup.references = findings_repo.normalize_references(
                        [*(dup.references or []), *findings_repo.normalize_references(args["references"])])
                await s.flush()
                await self._event("orchestrator", "finding", f"[{dup.severity}] refined: {title} @ {loc}")
                await self._hint_panel("findings", "the agent recorded a finding")
                return {"id": dup.id, "recorded": True, "merged": True}
            finding = await findings_repo.create(s, {
                "session_id": self.session_id, "run_id": self.run_id,
                "title": title, "severity": args.get("severity", "info"),
                "cvss": _resolve_cvss(args),
                "location": loc, "cwe": args.get("cwe"),
                "status": args.get("status", "candidate"), "remediation": args.get("remediation"),
                "decision_id": _current_decision.get(),
                "cvss_vector": args.get("cvss_vector"),
                "references": args.get("references"),
            })
            fid, sev = finding.id, finding.severity
            if loc:
                from urllib.parse import urlparse
                try:
                    host = urlparse(loc).hostname or loc
                except Exception:
                    host = loc
                recent = await proxy_repo.recent_for_host(s, self.session_id, host, limit=10)
                if recent:
                    await proxy_repo.bind_to_finding(s, [r.id for r in recent], fid)
                    evidence_req = recent[0].request_body or recent[0].url
                    evidence_resp = recent[0].response_body
                    if evidence_req:
                        finding.evidence_request = evidence_req
                    if evidence_resp:
                        finding.evidence_response = evidence_resp
                    await s.flush()
            if str(sev).lower() in ("critical", "high"):
                await notifications_repo.notify(
                    s,
                    kind="finding",
                    title=f"{str(sev).capitalize()} finding",
                    body=f"{title} @ {loc}" if loc else title,
                    link=f"sessions/{self.session_id}",
                )
        await self._event("orchestrator", "finding", f"[{sev}] {title} @ {loc}")
        await self._hint_panel("findings", "the agent recorded a finding")
        if self._kindspec.exploits and str(sev).lower() != "info":
            await self._advance_phase("Exploitation")
        return {"id": fid, "recorded": True}

    async def _capture_traffic(self, tool_name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        url = ""
        method = "GET"
        req_body = None
        resp_body = None
        status_code = 0
        content_type = None

        if tool_name == "run_command":
            cmd = args.get("command", "")
            output = result.get("output", "") if isinstance(result, dict) else str(result)
            if not any(kw in cmd.lower() for kw in ("curl", "wget", "http")):
                return
            url = cmd
            resp_body = output[:4000] if output else None
            method = "GET"
        elif tool_name == "browser_open":
            url = args.get("url", "")
            resp_body = str(result.get("title", ""))[:2000] if isinstance(result, dict) else None
            if isinstance(result, dict):
                status_code = result.get("status") if isinstance(result.get("status"), int) else 0
                content_type = (result.get("headers") or {}).get("content-type")
        elif tool_name in ("nmap_scan", "nuclei_scan", "web_discover"):
            url = args.get("target") or args.get("url") or ""
            method = tool_name.upper()
            resp_body = json.dumps(result)[:4000] if isinstance(result, dict) else None
        else:
            return

        if not url:
            return

        try:
            async with session_scope() as s:
                await proxy_repo.create_full(s, self.session_id, {
                    "method": method, "url": url, "status": status_code,
                    "length": str(len(resp_body or "")),
                    "request_body": req_body, "response_body": resp_body,
                    "content_type": content_type, "response_status": status_code,
                })
        except Exception:
            pass

    async def _record_loot(self, args: dict[str, Any]) -> dict[str, Any]:
        label = args.get("label", "loot")
        value = args.get("value", "")
        async with session_scope() as s:
            if await loot_repo.exists(s, self.session_id, label, value):
                return {"recorded": False, "duplicate": True}
            await loot_repo.create(s, {"session_id": self.session_id, "kind": args.get("kind", "other"),
                                       "label": label, "value": value, "source": args.get("source", "")})
        await self._event("orchestrator", "net", f"loot: {args.get('kind', 'item')} {label}")
        return {"recorded": True}

    async def _record_host(self, args: dict[str, Any]) -> dict[str, Any]:
        host = args.get("host", "")
        if not host:
            return {"recorded": False}
        async with session_scope() as s:
            if await hosts_repo.exists(s, self.session_id, host):
                return {"recorded": False, "duplicate": True}
            await hosts_repo.create(s, {"session_id": self.session_id, "host": host, "ip": args.get("ip"),
                                        "ports": args.get("ports") or [], "tech": args.get("tech") or [],
                                        "source": args.get("source", "")})
        await self._event("recon", "net", f"host: {host}")
        return {"recorded": True}

    async def _record_entity(self, args: dict[str, Any]) -> dict[str, Any]:
        etype = str(args.get("type", "")).strip() or "other"
        value = str(args.get("value", "")).strip()
        if not value:
            return {"recorded": False}
        async with session_scope() as s:
            entity = await intel_repo.add_entity(s, self.session_id, {
                "type": etype, "value": value, "label": args.get("label", ""),
                "source": args.get("source", ""), "meta": args.get("meta") or {}})
            related = str(args.get("relatedTo", "")).strip()
            if related:
                other = await intel_repo.find_value(s, self.session_id, related)
                if other is not None:
                    await intel_repo.add_relation(s, self.session_id, entity.id, other.id,
                                                  args.get("relation", "related"))
        await self._event("orchestrator", "net", f"intel: {etype} {value}")
        return {"recorded": True, "id": entity.id}
