"""The closing message of a run the operator stopped."""

from __future__ import annotations

from typing import Any

from ...db import session_scope
from ...logs import get_logger
from ...repositories import findings as findings_repo
from ...repositories import listeners as listeners_repo
from ...repositories import loot as loot_repo
from ...repositories import runs as runs_repo
from ...repositories import shells as shells_repo
from ...repositories import target_artifacts as artifacts_repo
from .plan import open_tasks

SEVERITIES = ("critical", "high", "medium", "low", "info")
FINDINGS_SHOWN = 5
TASKS_SHOWN = 8
OPEN_SHOWN = 8


def _more(total: int, shown: int) -> list[str]:
    return [f"- and {total - shown} more"] if total > shown else []


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def stop_message(findings: list, loot: int, shells: list, listeners: list, tracked: int,
                 tasks: list[dict[str, Any]] | None) -> str:
    """What the operator is told after pressing Stop. `tasks` is None when another message lists them."""
    lines = ["You stopped this run."]
    if findings:
        rank = {s: i for i, s in enumerate(SEVERITIES)}
        ordered = sorted(findings, key=lambda f: rank.get(f.severity, len(rank)))
        lines.append(f"Found: {_count(len(findings), 'finding', 'findings')} in this run.")
        lines += [f"- {f.title} ({f.severity})" for f in ordered[:FINDINGS_SHOWN]]
        lines += _more(len(ordered), FINDINGS_SHOWN)
    else:
        lines.append("Found: no findings in this run.")
    if loot:
        lines.append(f"The session holds {_count(loot, 'loot entry', 'loot entries')}.")
    if tasks is not None:
        left = open_tasks(tasks)
        if left:
            lines.append("Not finished:")
            lines += [f"- {t.get('title', '')}" for t in left[:TASKS_SHOWN]]
            lines += _more(len(left), TASKS_SHOWN)
        else:
            lines.append("Every task in the plan was closed." if tasks
                         else "No task plan was written, so REDCELL cannot list what was left untested.")
    live = [f"- shell {sh.id} from {sh.remote_addr}" for sh in shells]
    live += [f"- listener on {ls.bind}" for ls in listeners]
    if live:
        lines.append("Still open when the run stopped (shells and listeners can outlive a run):")
        lines += live[:OPEN_SHOWN] + _more(len(live), OPEN_SHOWN)
    else:
        lines.append("No reverse shell or listener was open.")
    if tracked:
        lines.append(f"On the target: {_count(tracked, 'tracked change', 'tracked changes')}. REDCELL is cleaning "
                     "up now and will post the result here.")
    else:
        lines.append("On the target: no tracked changes.")
    lines.append("Send a message to continue this run, or start a new run.")
    return "\n".join(lines)


class StoppingMixin:
    async def _stop_closing(self) -> None:
        """Tell the operator where a run they stopped was left. Nothing for a run that ended by itself."""
        try:
            async with session_scope() as s:
                run = await runs_repo.get(s, self.run_id)
            if run is None or run.status != "stopped":
                return
            if any(not t.done() for t in self._executor_tasks):
                await self._wind_down_executors()
            async with session_scope() as s:
                findings = [f for f in await findings_repo.list_for_session(s, self.session_id)
                            if f.run_id == self.run_id and f.status != "dismissed"]
                loot = await loot_repo.list_for_session(s, self.session_id)
                shells = await shells_repo.list_for_session(s, self.session_id, kind="reverse", status="running")
                listeners = await listeners_repo.list_for_session(s, self.session_id, status="listening")
                tracked = await artifacts_repo.outstanding(s, self.session_id)
            tasks = None if self._objective_state().text else self._plan_state()
            await self._message_operator(stop_message(
                findings, len(loot), [sh for sh in shells if sh.remote_addr], listeners, len(tracked), tasks))
        except Exception:
            get_logger("engine.stopping").warning("could not post the closing message for run %s", self.run_id,
                                                  exc_info=True)
