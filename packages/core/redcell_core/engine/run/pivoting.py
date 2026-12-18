"""Footholds: running commands on caught reverse shells and pivoting through them."""

from __future__ import annotations

from typing import Any

from ...config import settings
from ...db import session_scope
from ...repositories import shells as shells_repo
from .. import pivot, scope


class PivotMixin:
    async def _shell_exec(self, args: dict[str, Any], source: str = "orchestrator") -> dict[str, Any]:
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
        await self._event(source, "tool", f"[shell {shell_id[:8]}] $ {command[:100]}")
        try:
            timeout = float(args.get("timeout", 30) or 30)
        except (TypeError, ValueError):
            timeout = 30.0
        result = await pivot.FootholdRunner(self.bus, shell_id).run(command, timeout=min(timeout, 300))
        await self._advance_phase("Post-Exploitation")
        return {"output": result.output[:4000], "exitCode": result.exit_code, "timedOut": result.timed_out}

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
        if self._pivot is not None and self._pivot.active:
            return {"error": f"a pivot is already active through {self._pivot.shell_id}; close it first"}
        callback = (self.server.host if self.server is not None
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
