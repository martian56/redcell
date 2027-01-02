"""Decision logging: every agent tool call is recorded as an open/closed decision row."""

from __future__ import annotations

import contextvars
import json
import re
from typing import Any

from ...db import session_scope
from ...logs import get_logger
from ...repositories import decisions as decisions_repo
from ..context_window import agent_meter

_current_decision: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "redcell_current_decision", default=None)

_DECISION_ARGS_MAX = 2000
_DECISION_SUMMARY_MAX = 4000
_UNTRUSTED_FRAME_RE = re.compile(r"^\[REDCELL:/?UNTRUSTED [^\]]*\]$")
_TRUNCATED_ERROR_RE = re.compile(r'^\{\s*"error"\s*:\s*"(?P<msg>[^"]*)')
_BLOCK_PREFIXES = ("blocked", "command targets out-of-scope host")
_BLOCK_ERROR_MARKERS = ("is out of scope", "denied by interception rule", "denied by operator",
                        "was not approved in time", "cancelled because the run stopped")


def _decision_text(result: Any) -> str:
    if isinstance(result, str):
        text = result
    else:
        try:
            text = json.dumps(result, default=str)
        except Exception:
            text = str(result)
    kept = [line for line in text.splitlines() if not _UNTRUSTED_FRAME_RE.match(line.strip())]
    return "\n".join(kept).strip()


def _decision_summary(result: Any) -> str:
    return _decision_text(result)[:_DECISION_SUMMARY_MAX]


def _is_block_text(text: str, *, error: bool = False) -> bool:
    low = text.strip().lower()
    if low.startswith(_BLOCK_PREFIXES):
        return True
    return error and any(m in low for m in _BLOCK_ERROR_MARKERS)


def _decision_outcome(result: Any) -> str:
    if isinstance(result, dict):
        if result.get("blocked"):
            return "blocked"
        if result.get("interrupted"):
            return "interrupted"
        if result.get("error"):
            return "blocked" if _is_block_text(str(result["error"]), error=True) else "error"
        return "ok"
    text = _decision_text(result)
    if _is_block_text(text):
        return "blocked"
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except Exception:
            parsed = None
        if isinstance(parsed, dict):
            return _decision_outcome(parsed)
        if (m := _TRUNCATED_ERROR_RE.match(text)):
            return _decision_outcome({"error": m.group("msg") or "error"})
    return "ok"


class DecisionMixin:
    def _agent_id_of(self, name: str) -> str | None:
        """The id of the agent that is working right now, when `name` is that agent."""
        meter = agent_meter.get()
        if meter is not None:
            return meter.agent_id if meter.name == name else None
        return (getattr(self, "orch_id", "") or None) if name in ("orchestrator", "planner") else None

    async def _decision_open(self, agent: str, tool: str, args: Any, *, intent: str = "",
                             rationale: str = "", parent_id: str | None = None,
                             tokens: int = 0) -> str | None:
        try:
            raw = args if isinstance(args, str) else json.dumps(args, default=str)
            async with session_scope() as s:
                row = await decisions_repo.open(
                    s, run_id=self.run_id, session_id=self.session_id, agent=agent, tool=tool,
                    args=raw[:_DECISION_ARGS_MAX], intent=intent or "", rationale=rationale or "",
                    parent_id=parent_id, tokens=int(tokens or 0), agent_id=self._agent_id_of(agent),
                )
                return row.id
        except Exception:
            get_logger("engine.decisions").warning("could not open decision for %s", tool, exc_info=True)
            return None

    async def _decision_close(self, decision_id: str | None, result: Any, *,
                              outcome: str | None = None) -> None:
        if decision_id is None:
            return
        try:
            async with session_scope() as s:
                await decisions_repo.close(s, decision_id, result_summary=_decision_summary(result),
                                           outcome=outcome or _decision_outcome(result))
        except Exception:
            get_logger("engine.decisions").warning("could not close decision %s", decision_id, exc_info=True)
