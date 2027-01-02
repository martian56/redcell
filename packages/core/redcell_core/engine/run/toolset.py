"""Structured toolset integrations (nmap, nuclei, ffuf, metasploit) mixed into
LiveRunner. Each parses tool output into recorded hosts/findings and returns a
compact summary instead of raw text."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from ...config import settings
from ...db import session_scope
from ...repositories import listeners as listeners_repo
from ...repositories import shells as shells_repo
from .. import msf, nmap, pivot, scope, webscan
from ..host_merge import is_name, split_host

_NO_LISTENER = ("no REDCELL listener is open. Executors cannot open listeners: ask the orchestrator to "
                "call start_listener with a port first (it returns the callback address), then delegate "
                "again with that listener_port in the objective and rerun this tool with it.")


_FAILURE_OUTPUT = 1500
_SUBDOMAIN_RECORD_LIMIT = 100
_SECRET_RECORD_LIMIT = 30
_SECRET_SCAN_LIMIT = 200
_OWN_HOST_OPTIONS = frozenset({"LHOST", "SRVHOST", "REVERSELISTENERBINDHOST"})
_MSF_NOT_FOUND = re.compile(r"\bmsf(?:console|venom): (?:command )?not found")


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _subdomain_limit_note(total: int, recorded: int, not_recorded: int) -> str:
    return (f"Only the first {recorded} of {total} subdomains were recorded on the attack surface; "
            f"{not_recorded} were not recorded.")


def _secret_limit_note(total: int, recorded: int, omitted: int, rejected: int = 0) -> str:
    if rejected == 0:
        return (
            f"Only the first {recorded} of {total} secrets were recorded as findings; "
            f"{omitted} were not recorded."
        )
    if omitted == 0:
        verb = "was" if rejected == 1 else "were"
        return (
            f"Recorded {recorded} of {total} secrets as findings; "
            f"{rejected} {verb} skipped as already dismissed or covered."
        )
    return (
        f"Recorded {recorded} of {total} secrets as findings "
        f"({rejected} skipped as already dismissed or covered; "
        f"{omitted} omitted by the {_SECRET_RECORD_LIMIT}-finding cap)."
    )


def _scan_failure(tool: str, res: Any, problem: str | None = None) -> dict[str, Any] | None:
    """The error for a scan that did not finish. Nothing found by such a scan means nothing."""
    code = getattr(res, "exit_code", 0) or 0
    if not code and not problem:
        return None
    if code == 127:
        reason = f"{tool} is not installed in this image"
    else:
        reason = f"{tool} exited with code {code}" if code else problem
    out = {"error": f"The scan failed: {reason}. The target was not checked, so do not treat it as clean."}
    tail = (getattr(res, "output", "") or "").strip()[-_FAILURE_OUTPUT:]
    return {**out, "output": tail} if tail else out


class ToolsetMixin:
    async def _dispatch_toolset(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "nmap_scan":
            return await self._run_nmap(args)
        if name == "nuclei_scan":
            return await self._run_nuclei(args)
        if name == "web_discover":
            return await self._run_web_discover(args)
        if name == "msf_search":
            return await self._run_msf_search(args)
        if name == "msf_run":
            return await self._run_msf_run(args)
        if name == "msf_payload":
            return await self._run_msf_payload(args)
        if name == "scan_secrets":
            return await self._run_secret_scan(args)
        if name == "osint_subdomains":
            return await self._run_osint_subdomains(args)
        return {"error": f"unknown tool {name}"}

    async def _run_osint_subdomains(self, args: dict[str, Any]) -> dict[str, Any]:
        from .. import osint_tools
        domain = str(args.get("domain", "")).strip()
        if not domain:
            return {"error": "domain required"}
        exclusions = await self._current_exclusions()
        if scope.is_excluded(domain, exclusions):
            return await self._scope_block(domain)
        res = await self._exec(osint_tools.build_subfinder_command(domain))
        if self._was_interrupted(res):
            return {"interrupted": True}
        subs = [h for h in osint_tools.parse_subdomains(getattr(res, "output", "") or "", root=domain)
                if not scope.is_excluded(h, exclusions)]
        recorded = subs[:_SUBDOMAIN_RECORD_LIMIT]
        for host in recorded:
            await self._record_host({"host": host, "source": "subfinder"})
        omitted = len(subs) - len(recorded)
        limit_info = ({"not_recorded": omitted, "note": _subdomain_limit_note(len(subs), len(recorded), omitted)}
                      if omitted else {})
        if (failed := _scan_failure("subfinder", res)):
            if not subs:
                return failed
            return {**failed, "partial_subdomains": len(subs), "recorded": len(recorded), **limit_info}
        return {"ok": True, "subdomains": len(subs), "recorded": len(recorded), "sample": subs[:40], **limit_info}

    async def _run_secret_scan(self, args: dict[str, Any]) -> dict[str, Any]:
        from .. import secrets_scan
        path = str(args.get("path") or "/src").strip() or "/src"
        res = await self._exec(secrets_scan.build_grep_command(path, max_hits=_SECRET_SCAN_LIMIT + 1))
        if self._was_interrupted(res):
            return {"interrupted": True}
        raw_hits = secrets_scan.parse_grep_hits(getattr(res, "output", "") or "", max_hits=_SECRET_SCAN_LIMIT + 1)
        scan_truncated = len(raw_hits) > _SECRET_SCAN_LIMIT
        hits = raw_hits[:_SECRET_SCAN_LIMIT]
        attempted = hits[:_SECRET_RECORD_LIMIT]
        omitted = hits[_SECRET_RECORD_LIMIT:]
        recorded_count = 0
        rejected = 0
        for h in attempted:
            rec = await self._record_finding({
                "title": f"Hard-coded {h['kind'].lower()} in {h['file']}",
                "severity": "high",
                "location": f"{h['file']}:{h['line']}",
                "cwe": "CWE-798",
                "remediation": ("Remove the secret from source control, rotate it, and load it at "
                                "runtime from an environment variable or secret store."),
            })
            if isinstance(rec, dict) and rec.get("recorded") is False:
                rejected += 1
            else:
                recorded_count += 1
        not_recorded = len(omitted) + rejected
        limit_info: dict[str, Any] = {}
        if not_recorded:
            limit_info["not_recorded"] = not_recorded
            if omitted:
                limit_info["omitted"] = [f"{h['file']}:{h['line']}" for h in omitted]
            note = _secret_limit_note(
                len(hits), recorded_count, len(omitted), rejected
            )
            if scan_truncated:
                limit_info["truncated"] = True
                note += (
                    f" The scan hit the {_SECRET_SCAN_LIMIT}-match limit, so totals are lower bounds; "
                    "scan narrower path values to inspect remaining matches."
                )
            limit_info["note"] = note
        elif scan_truncated:
            limit_info["truncated"] = True
            limit_info["note"] = (
                f"The scan hit the {_SECRET_SCAN_LIMIT}-match limit, so totals are lower bounds; "
                "scan narrower path values to inspect remaining matches."
            )
        return {
            "ok": True,
            "secrets": len(hits),
            "recorded": recorded_count,
            "sample": hits[:20],
            **limit_info,
        }

    async def _run_nmap(self, args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("target", "")).strip()
        if not target:
            return {"error": "target required"}
        if (blocked := await self._scope_block(target)):
            return blocked
        pivoting = self._pivot is not None and self._pivot.active
        cmd = nmap.build_nmap_command(target, ports=args.get("ports"),
                                      service_detection=bool(args.get("service_detection")),
                                      scripts=bool(args.get("scripts")),
                                      connect_scan=pivoting)
        # Through a pivot, tunnel the connect scan over the SOCKS proxy so internal
        # hosts are reachable; discovered hosts are tagged as pivot-sourced.
        cmd = pivot.proxychains_wrap(cmd, pivoting)
        res = await self._exec(cmd)
        if self._was_interrupted(res):
            return {"interrupted": True}
        output = getattr(res, "output", "") or ""
        hosts = nmap.parse_nmap_xml(output)
        scanned = split_host(target)[0]
        named = len(hosts) == 1 and is_name(scanned)
        for h in hosts:
            await self._record_host({
                "host": scanned if named else (h["hostnames"][0] if h["hostnames"] else h["ip"]) or target,
                "ip": h["ip"],
                "ports": [{"port": p["port"], "service": p["service"], "version": p["version"]}
                          for p in h["ports"]],
                "source": "pivot" if pivoting else "nmap",
            }, by_address=not named)
        if (failed := _scan_failure("nmap", res, nmap.scan_problem(output))):
            return {**failed, "partial_hosts": len(hosts)} if hosts else failed
        open_ports = sum(len(h["ports"]) for h in hosts)
        ports_shown = [h["ports"][:20] + [p for p in h["ports"][20:] if "scripts" in p] for h in hosts]
        summary = [{"ip": h["ip"], "hostnames": h["hostnames"][:2], "ports": ports,
                    "timed_out": h["timed_out"], **({"scripts": h["scripts"]} if "scripts" in h else {})}
                   for i, (h, ports) in enumerate(zip(hosts, ports_shown, strict=True))
                   if i < 20 or "scripts" in h or any("scripts" in p for p in ports)]
        result = {"ok": True, "hosts_up": len(hosts), "open_ports": open_ports, "hosts": summary}
        if timed_out := [h["ip"] or "".join(h["hostnames"][:1]) for h in hosts if h["timed_out"]]:
            more = len(timed_out) - 20
            which = f"these hosts and {more} more" if more > 0 else "these hosts"
            result |= {"timed_out": timed_out[:20],
                       "note": f"nmap ran out of time on {which}, so their open ports are incomplete or unknown. "
                               "The time limit is per host, so scan them again with fewer ports."}
        return result

    async def _run_nuclei(self, args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("target", "")).strip()
        if not target:
            return {"error": "target required"}
        if (blocked := await self._scope_block(target)):
            return blocked
        cmd = webscan.build_nuclei_command(target, severity=args.get("severity"), tags=args.get("tags"))
        res = await self._exec(cmd)
        if self._was_interrupted(res):
            return {"interrupted": True}
        findings = webscan.parse_nuclei_jsonl(getattr(res, "output", "") or "", target=target)
        for f in findings:
            await self._record_finding(f)
        if (failed := _scan_failure("nuclei", res)):
            return {**failed, "partial_findings": [f["title"] for f in findings[:20]]} if findings else failed
        return {"ok": True, "findings": len(findings), "titles": [f["title"] for f in findings[:20]]}

    async def _run_web_discover(self, args: dict[str, Any]) -> dict[str, Any]:
        url = str(args.get("url", "")).strip()
        if not url:
            return {"error": "url required"}
        if (blocked := await self._scope_block(url)):
            return blocked
        vhost = args.get("mode") == "vhost"
        cmd = webscan.build_ffuf_command(url, wordlist=args.get("wordlist"), vhost=vhost)
        res = await self._exec(cmd)
        if self._was_interrupted(res):
            return {"interrupted": True}
        output = getattr(res, "output", "") or ""
        problem = None if webscan.has_ffuf_report(output) else "ffuf wrote no readable report"
        if (failed := _scan_failure("ffuf", res, problem)):
            return failed
        results = webscan.parse_ffuf_json(output, vhost=vhost)
        return {"ok": True, "found": len(results), "results": results[:50]}

    @staticmethod
    def _msf_missing(res: Any) -> dict[str, Any] | None:
        out = getattr(res, "output", "") or ""
        code = getattr(res, "exit_code", 0) or 0
        if code == 127 or _MSF_NOT_FOUND.search(out):
            return {"error": "Metasploit is not installed in this Kali image. The default image leaves it "
                             "out; use the full image, or install it with run_command "
                             "(apt-get install -y metasploit-framework) and retry."}
        return None

    async def _run_msf_search(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", "")).strip()
        if not query:
            return {"error": "query required"}
        res = await self._exec(msf.build_msf_search(query))
        if self._was_interrupted(res):
            return {"interrupted": True}
        if (missing := self._msf_missing(res)):
            return missing
        modules = msf.parse_msf_search(getattr(res, "output", "") or "")
        return {"ok": True, "count": len(modules), "modules": modules[:40]}

    async def _msf_target_block(self, args: dict[str, Any]) -> dict[str, Any] | None:
        options = args.get("options") if isinstance(args.get("options"), dict) else {}
        rhosts = options.get("RHOSTS") or options.get("RHOST") or options.get("rhosts")
        if rhosts:
            for tok in str(rhosts).replace(",", " ").split():
                if (blocked := await self._scope_block(tok)):
                    return blocked
        hosts = [str(v) for k, v in options.items()
                 if "HOST" in str(k).upper() and str(k).upper() not in _OWN_HOST_OPTIONS]
        return await self._exclusion_block(" ".join(hosts))

    async def _run_msf_run(self, args: dict[str, Any]) -> dict[str, Any]:
        module = str(args.get("module", "")).strip()
        if not msf.valid_module(module):
            return {"error": "invalid module path"}
        if (blocked := await self._msf_target_block(args)):
            return blocked
        options = args.get("options") if isinstance(args.get("options"), dict) else {}
        listener_port = _as_int(args.get("listener_port"))
        use_listener = bool(args.get("use_listener")) or listener_port is not None
        if not use_listener:
            cmd = msf.build_msf_run(module, {str(k): str(v) for k, v in options.items()})
            res = await self._exec(cmd)
            if self._was_interrupted(res):
                return {"interrupted": True}
            if (missing := self._msf_missing(res)):
                return missing
            return {"ok": True, "output": (getattr(res, "output", "") or "")[-3000:]}
        target = await self._open_listener_target(listener_port)
        if target is None:
            return {"error": _NO_LISTENER}
        lhost, lport, listener_id, _ = target
        payload = str(args.get("payload") or "").strip() or msf.default_listener_payload(module)
        if (bad := msf.reject_run_payload(payload)):
            return {"error": bad}
        before = await self._reverse_shell_ids()
        cmd = msf.build_msf_listener_run(module, {str(k): str(v) for k, v in options.items()},
                                         payload, lhost, lport)
        res = await self._exec(cmd)
        if self._was_interrupted(res):
            return {"interrupted": True}
        if (missing := self._msf_missing(res)):
            return missing
        shell_id = await self._await_new_shell(before)
        out: dict[str, Any] = {"ok": True, "output": (getattr(res, "output", "") or "")[-3000:],
                               "listenerId": listener_id, "payload": payload, "lhost": lhost,
                               "lport": lport, "shellArrived": shell_id is not None}
        if shell_id is not None:
            out["shellId"] = shell_id
            out["note"] = (f"a reverse shell arrived (id {shell_id}); it survives msfconsole exiting. "
                           "Continue post-exploitation with shell_exec on that shell id.")
        else:
            out["note"] = ("the module finished but no shell arrived during the wait; the exploit may not "
                           "have fired, or the callback is still in flight. Check the Terminals panel or "
                           "run_facts, and rerun if needed.")
        return out

    async def _run_msf_payload(self, args: dict[str, Any]) -> dict[str, Any]:
        payload = str(args.get("payload") or "").strip()
        if (bad := msf.reject_msfvenom_payload(payload)):
            return {"error": bad}
        fmt = str(args.get("format") or args.get("fmt") or "").strip()
        if not msf.valid_msfvenom_format(fmt):
            return {"error": "unsupported format; choose one of: " + ", ".join(sorted(msf._MSFVENOM_FORMATS))}
        encoder = str(args.get("encoder") or "").strip() or None
        if encoder and not msf.valid_msf_token(encoder):
            return {"error": "invalid encoder"}
        arch = str(args.get("arch") or "").strip() or None
        if arch and not msf.valid_msf_token(arch):
            return {"error": "invalid arch"}
        target = await self._open_listener_target(_as_int(args.get("listener_port")))
        if target is None:
            return {"error": _NO_LISTENER}
        lhost, lport, listener_id, bind_port = target
        name, path = msf.payload_output_path(payload, fmt, bind_port)
        cmd = msf.build_msfvenom_command(payload, fmt, lhost, lport, path, encoder=encoder, arch=arch)
        res = await self._exec(cmd)
        if self._was_interrupted(res):
            return {"interrupted": True}
        if (missing := self._msf_missing(res)):
            return missing
        sha, size = msf.parse_msfvenom_meta(getattr(res, "output", "") or "")
        if sha is None and size is None:
            tail = (getattr(res, "output", "") or "")[-500:]
            return {"error": f"msfvenom did not produce the payload. Output tail: {tail}"}
        return {"ok": True, "path": path, "name": name, "size": size, "sha256": sha,
                "payload": payload, "format": fmt, "lhost": lhost, "lport": lport,
                "listenerId": listener_id,
                "note": (f"payload written to {path} in the Kali container, wired to the open listener. "
                         "Deliver it to the target so it calls back; the caught shell then shows in the "
                         "Terminals panel for shell_exec.")}

    async def _open_listener_target(self, listener_port: int | None):
        """Resolve an open REDCELL listener to (lhost, lport, listener_id, bind_port), or None."""
        async with session_scope() as s:
            listeners = await listeners_repo.list_for_session(s, self.session_id, status="listening")
        if not listeners:
            return None
        chosen = None
        if listener_port is not None:
            for ls in listeners:
                if ls.bind.rpartition(":")[2] == str(listener_port):
                    chosen = ls
                    break
            if chosen is None:
                return None
        else:
            chosen = listeners[0]
        bind_port = _as_int(chosen.bind.rpartition(":")[2])
        if bind_port is None:
            return None
        lhost, lport = self._listener_lhost_lport(bind_port)
        return lhost, lport, chosen.id, bind_port

    def _listener_lhost_lport(self, port: int) -> tuple[str, str]:
        """The callback host and port a payload must dial: the address start_listener published
        for this port when known, else derived from the backend (remote host or callback host)."""
        entry = self._listener_callbacks.get(port)
        if entry and entry.get("callback"):
            host, _, cport = str(entry["callback"]).rpartition(":")
            if host:
                return host, (cport or str(port))
        vpn_host = self._vpn_callback_host() if hasattr(self, "_vpn_callback_host") else None
        if vpn_host:
            return vpn_host, str(port)
        remote = self.server is not None and getattr(self.backend, "kind", "") == "remote-docker"
        host = self.server.host if remote else settings.callback_host
        return host, str(port)

    async def _reverse_shell_ids(self) -> set[str]:
        async with session_scope() as s:
            shells = await shells_repo.list_for_session(s, self.session_id, kind="reverse", status="running")
        return {sh.id for sh in shells}

    async def _await_new_shell(self, before: set[str], timeout: float = 10.0,
                               interval: float = 0.5) -> str | None:
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        while True:
            new = await self._reverse_shell_ids() - before
            if new:
                return sorted(new)[0]
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(interval)
