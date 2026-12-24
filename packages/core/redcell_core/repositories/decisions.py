from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Agent, Decision
from . import ids
from ._query import owned_by, paginate


async def open(s: AsyncSession, *, run_id: str, session_id: str, agent: str, tool: str,
               args: str, intent: str = "", rationale: str = "", parent_id: str | None = None,
               tokens: int = 0, agent_id: str | None = None) -> Decision:
    row = Decision(id=ids.new_id("dec"), run_id=run_id, session_id=session_id,
                   parent_id=parent_id, agent=agent, agent_id=agent_id, intent=intent, tool=tool, args=args,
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


async def list_for_run(s: AsyncSession, run_id: str, *, owner: Agent | None = None, newest: bool = False,
                       limit: int | None = None, offset: int = 0) -> list[Decision]:
    stmt = select(Decision).where(Decision.run_id == run_id)
    if owner is not None:
        stmt = stmt.where(owned_by(owner, Decision.agent_id, Decision.agent, Decision.ts))
    stmt = paginate(stmt.order_by(Decision.seq.desc() if newest else Decision.seq.asc()), limit, offset)
    return list((await s.scalars(stmt)).all())
