"""The orchestrator's task plan: validation, compact rendering, persistence and carry-over between runs."""

from __future__ import annotations

import json
from typing import Any

from ...db import session_scope
from ...repositories import chat as chat_repo
from ...repositories import findings as findings_repo
from ...repositories import runs as runs_repo
from ..planning.handoff import handoff_for

PLAN_STATUSES = ("pending", "in_progress", "done", "dropped")
OPEN_STATUSES = ("pending", "in_progress")
MAX_PLAN_TASKS = 30
TITLE_MAX = 160
NOTE_MAX = 400
ID_MAX = 40
CLOSING_MAX = 1500
STALL_STEPS = 12

STALL_NUDGE = (
    f"[REDCELL] {STALL_STEPS} steps have passed with no change to the plan and no new finding. "
    "Update the plan with update_plan to reflect where things stand, or call finish if nothing "
    "useful remains."
)


def normalize_plan(raw: Any) -> tuple[list[dict[str, str]], str | None]:
    if not isinstance(raw, list):
        return [], "tasks must be a list of task objects"
    if len(raw) > MAX_PLAN_TASKS:
        return [], f"a plan holds at most {MAX_PLAN_TASKS} tasks; merge or drop some and send it again"
    tasks: list[dict[str, str]] = []
    seen: set[str] = set()
    for pos, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            return [], f"task {pos} must be an object with title, status and note"
        title = str(item.get("title") or "").strip()[:TITLE_MAX]
        if not title:
            return [], f"task {pos} needs a title"
        status = str(item.get("status") or "pending").strip().lower()
        if status not in PLAN_STATUSES:
            return [], (f"task {pos} has unknown status '{status}'; use one of "
                        + ", ".join(PLAN_STATUSES))
        tid = str(item.get("id") or "").strip()[:ID_MAX]
        if tid and tid in seen:
            return [], f"task id '{tid}' is used more than once"
        if tid:
            seen.add(tid)
        tasks.append({"id": tid, "title": title, "status": status,
                      "note": str(item.get("note") or "").strip()[:NOTE_MAX]})
    counter = 0
    for task in tasks:
        if task["id"]:
            continue
        counter += 1
        while f"t{counter}" in seen:
            counter += 1
        task["id"] = f"t{counter}"
        seen.add(task["id"])
    return tasks, None


def render_plan(tasks: list[dict[str, Any]]) -> str:
    lines = []
    for t in tasks:
        line = f"[{t.get('status', 'pending')}] {t.get('id', '')}: {t.get('title', '')}"
        if t.get("note"):
            line += f" ({t['note']})"
        lines.append(line)
    return "\n".join(lines)


def open_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [t for t in tasks if t.get("status") in OPEN_STATUSES]


def cut_short_note(reason: str, tasks: list[dict[str, Any]]) -> str:
    left = len(open_tasks(tasks))
    if not tasks:
        rest = "no task plan was written"
    else:
        rest = f"{left} plan item{'' if left == 1 else 's'} not done"
    return f"Stopped at the budget limit: {reason}, {rest}"


def cut_short_message(note: str, tasks: list[dict[str, Any]], *, can_continue: bool) -> str:
    lines = [f"{note}."]
    left = open_tasks(tasks)
    if left:
        lines.append("Not done:")
        lines += [f"- {t.get('title', '')}" for t in left]
    lines.append("Send a message to continue this run, or start a new run." if can_continue
                 else "Start a new run to carry on.")
    return "\n".join(lines)


def plan_context(tasks: list[dict[str, Any]]) -> str:
    if not tasks:
        return "[Current plan] No plan yet. Write one with update_plan before you delegate."
    return "[Current plan]\n" + render_plan(tasks)


def carry_over_text(plan: list[dict[str, Any]] | None, closing: str | None) -> str | None:
    closing = (closing or "").strip()[:CLOSING_MAX]
    if not plan and not closing:
        return None
    parts = ["The previous run in this session ended like this. Use it to decide where to start, "
             "and carry over any task that is still worth doing."]
    if plan:
        parts.append("Its final plan:\n" + render_plan(plan))
    if closing:
        parts.append("Its closing message to the operator:\n" + closing)
    return "\n\n".join(parts)


class PlanMixin:
    def _plan_state(self) -> list[dict[str, Any]]:
        tasks = getattr(self, "_plan_tasks", None)
        if tasks is None:
            tasks = self._plan_tasks = []
        return tasks

    async def _update_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        """Replace the run's plan with a validated copy of the given task list."""
        tasks, error = normalize_plan(args.get("tasks"))
        if error:
            return {"error": error}
        async with session_scope() as s:
            await runs_repo.set_plan(s, self.run_id, tasks)
        self._plan_tasks = tasks
        self._plan_rev = getattr(self, "_plan_rev", 0) + 1
        await self._event("orchestrator", "plan", json.dumps(tasks))
        await self._hint_panel("plan", "the agent wrote a task plan")
        return {"ok": True, "tasks": len(tasks), "open": len(open_tasks(tasks))}

    def _finish_guard(self) -> dict[str, Any] | None:
        pending = open_tasks(self._plan_state())
        if not pending or getattr(self, "_finish_warned", False):
            return None
        self._finish_warned = True
        return {
            "finish_deferred": True,
            "open_tasks": render_plan(pending),
            "note": ("These tasks are still open. Mark each one done or dropped (with a note) using "
                     "update_plan, then call finish again. Calling finish again ends the run regardless."),
        }

    async def _finding_total(self) -> int:
        try:
            async with session_scope() as s:
                counts = await findings_repo.counts_by_run(s, [self.run_id])
            return counts.get(self.run_id, 0)
        except Exception:
            return (getattr(self, "_stall_mark", None) or (0, 0))[1]

    async def _stall_nudge(self) -> str | None:
        if getattr(self, "_stall_nudged", False):
            return None
        mark = (getattr(self, "_plan_rev", 0), await self._finding_total())
        if mark != getattr(self, "_stall_mark", None):
            self._stall_mark = mark
            self._stall_steps = 0
            return None
        self._stall_steps = getattr(self, "_stall_steps", 0) + 1
        if self._stall_steps < STALL_STEPS:
            return None
        self._stall_nudged = True
        return STALL_NUDGE

    async def _previous_run_context(self) -> str | None:
        async with session_scope() as s:
            prev = await runs_repo.previous_in_session(s, self.run_id)
            if prev is None:
                return None
            planned = prev.id if prev.kind == runs_repo.PLANNING else None
            closing = await chat_repo.last_for_run(s, prev.id, "assistant")
            plan = list(prev.plan or [])
        if planned:
            return await handoff_for(planned)
        return carry_over_text(plan, closing.text if closing else None)
