"""Coverage tracking: which tools have touched which known hosts."""

from __future__ import annotations

from ...db import session_scope
from ...repositories import coverage as coverage_repo
from ...repositories import hosts as hosts_repo
from .. import scope


class CoverageMixin:
    async def _record_coverage(self, tool: str, hostname: str) -> None:
        if not hostname:
            return
        try:
            async with session_scope() as s:
                host = await hosts_repo.find_by_hostname(s, self.session_id, hostname)
                if host is not None:
                    await coverage_repo.record_hit(s, self.session_id, host.id, tool)
        except Exception:
            pass

    async def _record_coverage_for_command(self, command: str) -> None:
        for hostname in scope.hosts_in_command(command):
            await self._record_coverage("run_command", hostname)

    async def _record_coverage_for_url(self, tool: str, url: str) -> None:
        hostname = scope.target_host(url)
        await self._record_coverage(tool, hostname)
