"""Recording helpers: findings, loot, hosts, intel entities and captured traffic."""

from __future__ import annotations

import json
import re
import shlex
from typing import Any
from urllib.parse import quote

from ...cvss import Rating, rate
from ...cvss import merge as merge_rating
from ...db import session_scope
from ...repositories import finding_history as finding_history_repo
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories import intel as intel_repo
from ...repositories import loot as loot_repo
from ...repositories import notifications as notifications_repo
from ...repositories import proxy_entries as proxy_repo
from .. import context_window
from ..host_merge import clean_ports, find_host, merge_host, merge_tech, split_host
from ..scope import SHELLS, command_start, shell_c_script, shell_commands
from .decisions import _current_decision
from .evidence import matching

MAX_REQUESTS_PER_COMMAND = 10
MAX_BOUND_REQUESTS = 10
MAX_LOOKED_AT = 1000

_CURL_SHORT_ARG = frozenset("AbcCdDeEFHKmoPQrtTuUwxXyYz")
_CURL_LONG_ARG = frozenset({
    "url", "request", "data", "data-raw", "data-binary", "data-urlencode", "data-ascii", "json", "form",
    "form-string", "header", "proxy-header", "user-agent", "referer", "cookie", "cookie-jar", "output", "proxy",
    "preproxy", "user", "proxy-user", "write-out", "max-time", "connect-timeout", "retry", "retry-delay",
    "retry-max-time", "resolve", "connect-to", "cacert", "capath", "cert", "key", "pass", "config", "upload-file",
    "range", "dump-header", "interface", "limit-rate", "max-redirs", "output-dir", "socks4", "socks4a", "socks5",
    "socks5-hostname", "noproxy", "oauth2-bearer", "pinnedpubkey", "unix-socket", "abstract-unix-socket",
    "variable", "trace", "trace-ascii", "stderr", "speed-limit", "speed-time", "keepalive-time", "time-cond",
    "telnet-option", "quote", "ftp-port", "local-port", "dns-servers", "aws-sigv4", "ciphers", "cert-type",
    "key-type", "login-options", "mail-from", "mail-rcpt", "request-target", "tls-max", "expect100-timeout",
    "happy-eyeballs-timeout-ms", "netrc-file", "proto", "proto-redir", "proto-default", "service-name", "url-query",
})
_WGET_SHORT_ARG = frozenset("oaeOiBtTwQPlARDXIU")
_WGET_LONG_ARG = frozenset({
    "output-document", "output-file", "append-output", "execute", "input-file", "base", "tries", "timeout", "wait",
    "waitretry", "quota", "directory-prefix", "level", "accept", "reject", "domains", "exclude-domains",
    "exclude-directories", "include-directories", "user-agent", "header", "post-data", "post-file", "body-data",
    "body-file", "method", "referer", "user", "password", "http-user", "http-password", "load-cookies",
    "save-cookies", "proxy-user", "proxy-password", "ca-certificate", "ca-directory", "certificate",
    "certificate-type", "private-key", "private-key-type", "bind-address", "limit-rate", "dns-timeout",
    "connect-timeout", "read-timeout", "config", "restrict-file-names", "local-encoding", "remote-encoding",
    "default-page", "secure-protocol", "report-speed", "progress",
})
_FALLBACK_RE = re.compile(r"(?:^|[\s;&|(`])(curl|wget)\s+([^;&|\n`)]*)", re.I)


def _is_http(token: str) -> bool:
    return token[:8].lower().startswith(("http://", "https://"))


def _host_has_variable(url: str) -> bool:
    authority = re.split(r"[/?#]", url.split("://", 1)[1], maxsplit=1)[0]
    return not authority or "$" in authority or "`" in authority


def _urlencode_curl_data(val: str) -> str:
    if "=" in val:
        name, _eq, content = val.partition("=")
        if name:
            return f"{name}={quote(content, safe='')}"
        return quote(content, safe="")
    name, at, path = val.partition("@")
    if at:
        return f"{name}=@{path}" if name else val
    return quote(val, safe="")


def _parse_curl(args: list[str]) -> tuple[str, str, str | None] | None:
    url: str | None = None
    method: str | None = None
    data: list[str] = []
    query: list[str] = []
    head = get = upload = positional = False
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if positional or not a.startswith("-") or a == "-":
            if url is None and _is_http(a):
                url = a
            continue
        if a == "--":
            positional = True
            continue
        if a.startswith("--"):
            name, eq, val = a[2:].partition("=")
            name = name.lower()
            if name in _CURL_LONG_ARG:
                if not eq:
                    val = args[i] if i < len(args) else ""
                    i += 1
                if name == "url":
                    if url is None and _is_http(val):
                        url = val
                elif name == "request":
                    method = val
                elif name.startswith(("data", "form")) or name == "json":
                    data.append(val)
                    if not name.startswith("form"):
                        query.append(_urlencode_curl_data(val) if name == "data-urlencode" else val)
                elif name == "upload-file":
                    upload = True
            elif name == "head":
                head = True
            elif name == "get":
                get = True
            continue
        for k, ch in enumerate(a[1:], start=1):
            if ch in _CURL_SHORT_ARG:
                val = a[k + 1:]
                if not val:
                    val = args[i] if i < len(args) else ""
                    i += 1
                if ch == "X":
                    method = val
                elif ch in "dF":
                    data.append(val)
                    if ch == "d":
                        query.append(val)
                elif ch == "T":
                    upload = True
                break
            if ch == "I":
                head = True
            elif ch == "G":
                get = True
    if url is None:
        return None
    if method:
        verb = method.upper()
    elif head:
        verb = "HEAD"
    elif get:
        verb = "GET"
    elif upload:
        verb = "PUT"
    else:
        verb = "POST" if data else "GET"
    if not get:
        return verb, url, "&".join(data) if data else None
    while query and not query[0]:
        query.pop(0)
    if query:
        base, hash_sep, frag = url.partition("#")
        _, mark, existing = base.partition("?")
        sep = "?" if not mark else "" if not existing or existing.endswith("&") else "&"
        url = f"{base}{sep}{'&'.join(query)}{hash_sep}{frag}"
    return verb, url, None


def _parse_wget(args: list[str]) -> tuple[str, str, str | None] | None:
    url: str | None = None
    method: str | None = None
    data: list[str] = []
    spider = positional = False
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if positional or not a.startswith("-") or a == "-":
            if url is None and _is_http(a):
                url = a
            continue
        if a == "--":
            positional = True
            continue
        if a.startswith("--"):
            name, eq, val = a[2:].partition("=")
            name = name.lower()
            if name in _WGET_LONG_ARG:
                if not eq:
                    val = args[i] if i < len(args) else ""
                    i += 1
                if name == "method":
                    method = val
                elif name in ("post-data", "post-file", "body-data", "body-file"):
                    data.append(val)
                    if name.startswith("post") and not method:
                        method = "POST"
            elif name == "spider":
                spider = True
            continue
        for k, ch in enumerate(a[1:], start=1):
            if ch in _WGET_SHORT_ARG:
                if not a[k + 1:]:
                    i += 1
                break
    if url is None:
        return None
    verb = method.upper() if method else ("HEAD" if spider else "GET")
    return verb, url, "&".join(data) if data else None


_PARSERS = {"curl": _parse_curl, "wget": _parse_wget}


def _add_request(found: list[dict[str, Any]], req: tuple[str, str, str | None] | None, nested: bool) -> None:
    if req is None or len(found) >= MAX_REQUESTS_PER_COMMAND:
        return
    method, url, body = req
    if not _is_http(url) or _host_has_variable(url):
        return
    found.append({"method": method, "url": url, "body": body, "nested": nested})


def _collect_fallback(text: str, found: list[dict[str, Any]]) -> None:
    for m in _FALLBACK_RE.finditer(text):
        try:
            args = shlex.split(m.group(2))
        except ValueError:
            args = [a.strip("'\"") for a in m.group(2).split()]
        _add_request(found, _PARSERS[m.group(1).lower()](args), True)


def _collect_requests(text: str, nested: bool, depth: int, found: list[dict[str, Any]]) -> None:
    if depth > 4 or len(found) >= MAX_REQUESTS_PER_COMMAND:
        return
    try:
        cmds, subs = shell_commands(text)
    except ValueError:
        _collect_fallback(text, found)
        return
    for sub in subs:
        _collect_requests(sub, True, depth + 1, found)
    for words, _redirs, _lead in cmds:
        start = command_start(words)
        if start >= len(words):
            continue
        name = words[start].rsplit("/", 1)[-1].lower()
        if name in _PARSERS:
            _add_request(found, _PARSERS[name](words[start + 1:]), nested)
        elif name in SHELLS:
            script = shell_c_script(words[start + 1:])
            if script:
                _collect_requests(script, nested, depth + 1, found)


def http_requests(command: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    _collect_requests(command or "", False, 0, found)
    return found


def _traffic_row(method: str, url: str, status: int, request_body: str | None, response_body: str | None,
                 content_type: str | None) -> dict[str, Any]:
    return {"method": method, "url": url, "status": status, "length": str(len(response_body or "")),
            "request_body": request_body, "response_body": response_body, "content_type": content_type,
            "response_status": status}


_EVIDENCE_MAX = 20000


def _append_evidence(current: str | None, extra: str) -> str:
    text = f"{current}\n\n{extra}" if current else extra
    return text[-_EVIDENCE_MAX:]


def _with_rating(result: dict[str, Any], rating: Rating) -> dict[str, Any]:
    if rating.notes:
        result["severity"] = rating.severity
        result["cvss"] = rating.cvss
        result["adjusted"] = "; ".join(rating.notes)
    return result


def _executor_id() -> str | None:
    meter = context_window.agent_meter.get()
    return meter.agent_id if meter is not None and meter.role == "executor" else None


class RecordingMixin:
    async def _record_finding(self, args: dict[str, Any]) -> dict[str, Any]:
        title = args.get("title", "finding")
        loc = args.get("location", "")
        rating = rate(args.get("severity", "info"), args.get("cvss"), args.get("cvss_vector"))
        async with session_scope() as s:
            await findings_repo.lock_session(s, self.session_id)
            wanted = str(args.get("id") or "").strip()
            if wanted:
                target = await findings_repo.get(s, wanted)
                if target is None or target.session_id != self.session_id or target.status == "dismissed":
                    return {"recorded": False, "error": f"no open finding {wanted} in this session; "
                                                       "leave id out to record a new finding"}
            else:
                # Idempotent: a resumed step must not double-record the same finding.
                same = await findings_repo.existing(s, self.session_id, title, loc)
                if same is not None and same.status == "dismissed":
                    return {"recorded": False, "duplicate": True, "id": same.id}
                target = same
            if target is None:
                rows = await findings_repo.list_open(s, self.session_id)
                default = findings_repo.default_host(getattr(self, "targets", None))
                text = " ".join(str(args.get(k) or "") for k in ("title", "remediation", "evidence"))
                covered = findings_repo.rollup_of(rows, title, loc, text, args.get("cwe"), default)
                if covered:
                    await self._event("orchestrator", "finding",
                                      f"not recorded, repeats {', '.join(covered)}: {title}")
                    return {"recorded": False, "rollup": True, "covered_by": covered,
                            "note": ("Not recorded: this restates findings already on record "
                                     f"({', '.join(covered)}). Record one finding per weakness. To add "
                                     "detail to one of them, call record_finding again with its id.")}
                target = findings_repo.find_match(rows, title, loc, args.get("cwe"), default)
            if target is not None:
                target = await findings_repo.lock(s, target.id)
                before = findings_repo.severity_rank(target.severity)
                rating = await self._merge_finding(s, target, args, rating, correct=bool(wanted))
                await self._bind_traffic(s, target, title, loc, fresh=False)
                fid, sev, kept = target.id, target.severity, target.title
                if findings_repo.severity_rank(sev) > before:
                    await self._notify_severe(s, fid, sev, kept)
            else:
                finding = await findings_repo.create(s, {
                    "session_id": self.session_id, "run_id": self.run_id,
                    "title": title, "severity": rating.severity,
                    "cvss": rating.cvss,
                    "location": loc, "cwe": args.get("cwe"),
                    "status": args.get("status", "candidate"), "remediation": args.get("remediation"),
                    "decision_id": _current_decision.get(),
                    "cvss_vector": rating.vector,
                    "references": args.get("references"),
                })
                fid, sev = finding.id, finding.severity
                await self._bind_traffic(s, finding, title, loc, fresh=True)
                if args.get("evidence"):
                    finding.evidence_response = _append_evidence(finding.evidence_response, str(args["evidence"]))
                    await s.flush()
                await self._notify_severe(s, fid, sev, title)
        await self._hint_panel("findings", "the agent recorded a finding")
        if target is not None:
            await self._event("orchestrator", "finding", f"[{sev}] merged into {fid}: {title} @ {loc}")
            return _with_rating({"id": fid, "recorded": True, "merged": True, "merged_into": fid,
                                 "note": (f"Same issue as {fid} ({kept}), so it was merged into that finding "
                                          f"instead of recorded again. Its severity is now {sev}. Pass id {fid} "
                                          "to add more to it.")}, rating)
        await self._event("orchestrator", "finding", f"[{sev}] {title} @ {loc}")
        if self._kindspec.exploits and str(sev).lower() != "info":
            await self._advance_phase("Exploitation")
        return _with_rating({"id": fid, "recorded": True}, rating)

    async def _notify_severe(self, s, finding_id: str, severity: str, title: str) -> None:
        if str(severity).lower() not in ("critical", "high"):
            return
        await notifications_repo.notify(
            s,
            kind="finding",
            title=f"{str(severity).capitalize()} finding",
            body=notifications_repo.short(title),
            link=notifications_repo.finding_link(self.session_id, finding_id),
        )

    async def _merge_finding(self, s, target, args: dict[str, Any], rating: Rating, correct: bool = False) -> Rating:
        title = str(args.get("title") or "")
        edited = await finding_history_repo.operator_fields(s, target.id)
        if edited & {"severity", "cvss", "cvss_vector"}:
            notes = [] if (rating.severity, rating.cvss) == (target.severity, target.cvss) else [
                f"kept severity {target.severity} and CVSS {target.cvss}, which the operator set"]
            kept = Rating(target.severity, target.cvss, target.cvss_vector, notes)
        else:
            kept = merge_rating(target.severity, target.cvss, target.cvss_vector, rating)
        target.severity, target.cvss, target.cvss_vector = kept.severity, kept.cvss, kept.vector
        if correct:
            for field in ("title", "location", "remediation"):
                value = str(args.get(field) or "").strip()
                if value and field not in edited:
                    setattr(target, field, value)
        if not target.cwe and args.get("cwe") and "cwe" not in edited:
            from ...cwe import normalize_cwe_id
            target.cwe = normalize_cwe_id(args["cwe"]) or str(args["cwe"])
        if not target.remediation and args.get("remediation") and "remediation" not in edited:
            target.remediation = args["remediation"]
        if args.get("status") == "verified" and target.status == "candidate":
            target.status = "verified"
        if args.get("references") and "references" not in edited:
            target.references = findings_repo.normalize_references(
                [*(target.references or []), *findings_repo.normalize_references(args["references"])])
        evidence = str(args.get("evidence") or "").strip()
        if evidence and evidence not in (target.evidence_response or ""):
            head = f"{title} @ {args.get('location', '')}".strip(" @")
            target.evidence_response = _append_evidence(target.evidence_response, f"[{head}]\n{evidence}")
        await s.flush()
        return kept

    def _sent_by(self) -> dict[str, str | None]:
        """Which agent of this run sent each captured request."""
        if "_traffic_senders" not in self.__dict__:
            self._traffic_senders: dict[str, str | None] = {}
        return self._traffic_senders

    async def _bind_traffic(self, s, finding, title: str, loc: str, fresh: bool) -> None:
        """Link the requests that show this finding. The orchestrator sends none itself, so for a finding it
        records from a report the requests of all its executors count."""
        if not loc:
            return
        agent = _executor_id()
        own = [entry_id for entry_id, sender in self._sent_by().items() if agent is None or sender == agent]
        if not own:
            return
        entries = await proxy_repo.unbound(s, self.session_id, own[-MAX_LOOKED_AT:])
        default = findings_repo.default_host(getattr(self, "targets", None))
        found = matching(entries, title, loc, default)[:MAX_BOUND_REQUESTS]
        if not found:
            return
        await proxy_repo.bind_to_finding(s, self.session_id, [r.id for r in found], finding.id)
        if fresh:
            evidence_req = found[0].request_body or found[0].url
            evidence_resp = found[0].response_body
            if evidence_req:
                finding.evidence_request = evidence_req
            if evidence_resp:
                finding.evidence_response = evidence_resp
        await s.flush()

    async def _findings_roster(self, limit: int = 60) -> str:
        async with session_scope() as s:
            rows = await findings_repo.list_open(s, self.session_id)
        if not rows:
            return ""
        lines = [f"- {f.id} [{f.severity}] {f.title}" + (f" @ {f.location}" if f.location else "")
                 for f in rows[:limit]]
        if len(rows) > limit:
            lines.append(f"({len(rows) - limit} more not shown)")
        return ("Findings already recorded in this session. Do not record these again; to add evidence or "
                "correct one, call record_finding with its id:\n" + "\n".join(lines))

    async def _capture_traffic(self, tool_name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        rows: list[dict[str, Any]] = []
        if tool_name == "run_command":
            output = (result.get("output") or "") if isinstance(result, dict) else str(result)
            requests = http_requests(args.get("command", ""))
            top = [r for r in requests if not r["nested"]]
            owner = top[0] if len(top) == 1 else None
            for r in requests:
                resp_body = output[:4000] if r is owner and output else None
                rows.append(_traffic_row(r["method"], r["url"], 0, r["body"], resp_body, None))
        elif tool_name == "browser_open":
            status_code = 0
            content_type = None
            resp_body = str(result.get("title", ""))[:2000] if isinstance(result, dict) else None
            if isinstance(result, dict):
                status_code = result.get("status") if isinstance(result.get("status"), int) else 0
                content_type = (result.get("headers") or {}).get("content-type")
            rows.append(_traffic_row("GET", args.get("url", ""), status_code, None, resp_body, content_type))
        elif tool_name in ("nmap_scan", "nuclei_scan", "web_discover"):
            resp_body = json.dumps(result)[:4000] if isinstance(result, dict) else None
            rows.append(_traffic_row(tool_name.upper(), args.get("target") or args.get("url") or "", 0, None,
                                     resp_body, None))
        rows = [row for row in rows if row["url"]]
        if not rows:
            return

        try:
            async with session_scope() as s:
                saved = [await proxy_repo.create_full(s, self.session_id, row) for row in rows]
        except Exception:
            return
        agent = _executor_id()
        self._sent_by().update({entry.id: agent for entry in saved if entry is not None})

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

    async def _record_host(self, args: dict[str, Any], *, by_address: bool = False) -> dict[str, Any]:
        host, port = split_host(args.get("host", ""))
        if not host:
            return {"recorded": False}
        ip = args.get("ip")
        ports = clean_ports(args.get("ports"))
        if port is not None and all(p["port"] != port for p in ports):
            ports.append({"port": port, "service": ""})
        tech = merge_tech([], args.get("tech"))
        async with session_scope() as s:
            await hosts_repo.lock_session(s, self.session_id)
            row = find_host(await hosts_repo.list_for_session(s, self.session_id), host, ip, by_address=by_address)
            if row is None:
                await hosts_repo.create(s, {"session_id": self.session_id, "host": host, "ip": ip,
                                            "ports": ports, "tech": tech, "source": args.get("source", "")})
            elif not merge_host(row, ip, ports, tech):
                return {"recorded": False, "duplicate": True}
            known, count = (row.host, len(row.ports or [])) if row is not None else (None, 0)
        if known is not None:
            await self._event("recon", "net", f"host updated: {known} ({count} ports known)")
            return {"recorded": True, "merged_into": known}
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
