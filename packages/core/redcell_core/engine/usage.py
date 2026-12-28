"""Book model calls made outside a run, such as a report or a retest."""

from __future__ import annotations

from typing import Any

from ..db import session_scope
from ..logs import get_logger
from ..repositories import runs as runs_repo
from . import context_window

_log = get_logger("engine.usage")


async def book_session_call(session_id: str, out: dict[str, Any], messages: list[dict[str, Any]],
                            model: tuple[str, str], run_id: str | None = None) -> None:
    """Add one answer to `run_id`, or to the session's latest run when that is not known.

    The answer is already paid for, so a failure here is logged and never reaches the caller."""
    tokens, cost = 0, 0.0
    try:
        context_window.fill_usage(out, context_window.estimate_tokens(messages), model)
        tokens, cost = int(out.get("usage_tokens") or 0), float(out.get("cost") or 0.0)
        if not (tokens or cost):
            return
        async with session_scope() as s:
            rid = await runs_repo.to_charge(s, session_id, run_id)
            if rid is not None:
                await runs_repo.set_meters(s, rid, tokens, cost, 0, input_delta=int(out.get("input_tokens") or 0),
                                           output_delta=int(out.get("output_tokens") or 0))
    except Exception:
        _log.exception("could not book %s tokens and $%s of a %s/%s call on session %s",
                       tokens, cost, model[0], model[1], session_id)
