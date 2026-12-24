from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Decision
from . import ids
from ._query import paginate


async def open(s: AsyncSession, *, run_id: str, session_id: str, agent: str, tool: str,
               args: str, intent: str = "", rationale: str = "", parent_id: str | None = None,
               tokens: int = 0) -> Decision:
    row = Decision(id=ids.new_id("dec"), run_id=run_id, session_id=session_id,
                   parent_id=parent_id, agent=agent, intent=intent, tool=tool, args=args,
                   result_summary="", outcome="pending", rationale=rationale,
                   tokens=tokens, ts=ids.now_iso())
    s.add(row)
    await s.flush()
    return row


async def close(s: AsyncSession, decision_id: str, *, result_summary: str, outcome: str) -> None:
    row = await s.get(Decision, decision_id)
    if row is None:
        return
    row.result_summary = result_summary
    row.outcome = outcome
    await s.flush()


async def list_for_run(s: AsyncSession, run_id: str, *, agent: str | None = None, newest: bool = False,
                       limit: int | None = None, offset: int = 0) -> list[Decision]:
    stmt = select(Decision).where(Decision.run_id == run_id)
    if agent:
        stmt = stmt.where(Decision.agent == agent)
    stmt = paginate(stmt.order_by(Decision.seq.desc() if newest else Decision.seq.asc()), limit, offset)
    return list((await s.scalars(stmt)).all())
