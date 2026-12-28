"""Operator messages and executor reports on their way to the orchestrator.

Both stay in Redis until the step that used them is saved, so a run that fails or restarts reads them again."""

from __future__ import annotations

import uuid
from typing import Any

from ... import steer
from ...db import session_scope
from ...logs import get_logger
from ...repositories import agents as agents_repo
from ...repositories.ids import now_iso
from .executor import _short_outcome

LOST_SHOWN = 300


def lost_note(lost: list[dict[str, Any]]) -> str:
    lines = ["These executors were stopped before they could report, and they are not running anymore. What they "
             "recorded is saved. Check it, and delegate the rest again if it is still needed:"]
    lines += [f"- {e.get('agent', 'executor')}: {str(e.get('objective') or 'no objective saved')[:LOST_SHOWN]}"
              for e in lost]
    return "\n".join(lines)


class HandoffMixin:
    async def _waiting_messages(self) -> list[dict[str, Any]]:
        handled = getattr(self, "_handled_messages", None) or set()
        return [d for d in await steer.read_steer(self.run_id)
                if not (isinstance(d, dict) and d.get("id") in handled)]

    async def _settle(self, state: dict[str, Any] | None) -> dict[str, Any]:
        """Take what a saved step used off the queues, and return the state with only the ids still queued."""
        state = dict(state or {})
        messages, reports = state.pop("used_messages", None) or [], state.pop("used_reports", None) or []
        if messages:
            self._handled_messages = (getattr(self, "_handled_messages", None) or set()) | set(messages)
            if await steer.ack_steer(self.run_id, messages):
                messages = []
        if reports and await steer.ack_reports(self.run_id, reports):
            reports = []
        return {**state, "used_messages": messages, "used_reports": reports}

    def _take_used_reports(self) -> list[str]:
        used = getattr(self, "_used_reports", None) or []
        self._used_reports = []
        return used

    async def _keep_report(self, agent_name: str, report: Any, entry_id: str | None = None) -> bool:
        entry = {"id": entry_id or uuid.uuid4().hex, "agent": agent_name, "report": report}
        stored = await steer.keep_report(self.run_id, entry)
        self._executor_reports.append(entry)
        return stored

    async def _restore_handoffs(self, saved: dict[str, Any] | None) -> None:
        """Bring back the reports an earlier start of this run did not use, and the executors it lost."""
        used = set((await self._settle(saved))["used_reports"])
        try:
            async with session_scope() as s:
                rows = await agents_repo.unreported(s, self.run_id)
                stored = {e["id"]: e for e in await steer.kept_reports(self.run_id)} if rows else {}
                for row in rows:
                    if row.id in stored:
                        await agents_repo.update(s, row.id, status="done",
                                                 outcome=_short_outcome(stored[row.id]["report"].get("summary")),
                                                 finished_at=row.finished_at or now_iso())
                        continue
                    if not await steer.keep_report(self.run_id, {
                            "id": f"lost-{row.id}", "agent": row.name, "objective": row.objective or row.action,
                            "lost": True}):
                        await agents_repo.close_unreported(s, row, agents_repo.STOPPED_EARLY)
                        continue
                    await agents_repo.close_unreported(s, row)
        except Exception:
            get_logger("engine.handoff").warning("could not list the lost executors of run %s", self.run_id,
                                                 exc_info=True)
        kept = [e for e in await steer.kept_reports(self.run_id) if e["id"] not in used]
        self._lost_executors = [e for e in kept if e.get("lost")]
        self._executor_reports = [e for e in kept if not e.get("lost")] + self._executor_reports

    def _take_lost_note(self) -> str | None:
        lost = getattr(self, "_lost_executors", None) or []
        if not lost:
            return None
        self._lost_executors = []
        self._used_reports = [*(getattr(self, "_used_reports", None) or []), *(e["id"] for e in lost)]
        return lost_note(lost)
