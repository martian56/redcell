"""Footholds: running commands on caught reverse shells and pivoting through them."""

from __future__ import annotations

from typing import Any

from ...config import settings
from ...db import session_scope
from ...repositories import shells as shells_repo
from .. import pivot, scope


class PivotMixin:
    async def _list_shells(self, args: dict[str, Any] | None = None) -> dict[str, Any]:
        async with session_scope() as s:
            shells = await shells_repo.list_for_session(s, self.session_id, kind="reverse", status="running")
        return {
            "count": len(shells),
            "shells": [{"id": sh.id, "remote": sh.remote_addr or sh.host, "label": sh.label}
                       for sh in shells],
            "note": "Live reverse shells in this session. Pass one of these ids as shellId to shell_exec.",
        }

    def _caught_shells_note(self) -> str:
        from .. import caught
        fresh = [c for c in caught.recent(self.session_id)
                 if c["id"] not in self._reported_caught_shells]
        if not fresh:
            return ""
        for c in fresh:
            self._reported_caught_shells.add(c["id"])
        listed = ", ".join(f"{c['id']} ({c['remote']})" for c in fresh)
        return (f"\n\n[REDCELL] New reverse shell(s) caught: {listed}. "
                "Run commands on one with shell_exec using its id, or call list_shells to see "
                "every live shell in this session.")

    async def _excluded_shell_block(self, shell: Any) -> dict[str, Any] | None:
        remote = str(shell.remote_addr or shell.host or "")
        if not scope.is_excluded(remote, await self._current_exclusions()):
            return None
        return {"error": f"blocked: this shell is on {remote}, which is excluded; do not touch excluded hosts"}

    async def _shell_exec_block(self, args: dict[str, Any]) -> dict[str, Any] | None:
        shell_id = str(args.get("shellId", "")).strip()
        command = str(args.get("command", "")).strip()
        if not shell_id or not command:
            return {"error": "shellId and command are required"}
        if scope.is_destructive(command):
            return {"error": "blocked: the scope guardrail refused a destructive command"}
        async with session_scope() as s:
            shell = await shells_repo.get(s, shell_id)
        if shell is None or shell.session_id != self.session_id:
            return {"error": "reverse shell not found in this session"}
        if shell.kind != "reverse" or shell.status != "running":
            return {"error": "target must be a running reverse shell"}
        return await self._excluded_shell_block(shell) or await self._exclusion_block(command)

    async def _shell_exec(self, args: dict[str, Any], source: str = "orchestrator") -> dict[str, Any]:
        if (blocked := await self._shell_exec_block(args)):
            return blocked
        shell_id = str(args.get("shellId", "")).strip()
        command = str(args.get("command", "")).strip()
        await self._event(source, "tool", f"[shell {shell_id[:8]}] $ {command[:100]}")
        try:
            timeout = float(args.get("timeout", 30) or 30)
        except (TypeError, ValueError):
            timeout = 30.0
        runner = pivot.FootholdRunner(self.bus, shell_id, shell_type=pivot.infer_shell_type(shell.label) or "auto")
        result = await runner.run(command, timeout=min(timeout, 300))
        await self._advance_phase("Post-Exploitation")
        output, note = await self._clip_output(result.output)
        out = {"output": output, "exitCode": result.exit_code, "timedOut": result.timed_out}
        return {**out, "note": note} if note else out

    async def _open_pivot(self, shell_id: str) -> dict[str, Any]:
        """Route tool traffic through a caught reverse shell so internal hosts
        become reachable. Needs a docker backend where the shell and the exec
        container share a host network (the remote/VPS topology)."""
        if not shell_id:
            return {"error": "shellId required (the caught reverse shell to pivot through)"}
        if getattr(self.backend, "kind", "") not in ("local-docker", "remote-docker"):
            return {"error": "pivoting needs a live docker execution backend"}
        async with session_scope() as s:
            shell = await shells_repo.get(s, shell_id)
        if shell is None or shell.session_id != self.session_id:
            return {"error": "reverse shell not found in this session"}
        if shell.kind != "reverse" or shell.status != "running":
            return {"error": "pivot target must be a running reverse shell"}
        if (blocked := await self._excluded_shell_block(shell)):
            return blocked
        if self._pivot is not None and self._pivot.active:
            return {"error": f"a pivot is already active through {self._pivot.shell_id}; close it first"}
        vpn_host = self._vpn_callback_host() if hasattr(self, "_vpn_callback_host") else None
        callback = vpn_host or (self.server.host if self.server is not None
                                and getattr(self.backend, "kind", "") == "remote-docker"
                                else settings.callback_host)
        pm = pivot.PivotManager(self.backend, self.bus, callback)
        result = await pm.open(shell_id)
        if result.get("ok"):
            self._pivot = pm
            await self._advance_phase("Post-Exploitation")
            await self._event("orchestrator", "net", f"pivot up through {shell_id} -> {result.get('socks')}")
        else:
            await self._event("orchestrator", "steer", f"pivot failed: {result.get('detail', 'unknown')}")
        return result

    async def _close_pivot(self) -> dict[str, Any]:
        if self._pivot is None:
            return {"ok": True, "note": "no active pivot"}
        await self._pivot.close()
        self._pivot = None
        await self._event("orchestrator", "net", "pivot closed")
        return {"ok": True}
