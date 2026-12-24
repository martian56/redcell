from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Agent, AgentEdge
from . import ids

_CLOSED_OUTCOMES = {"idle": "The run was stopped", "failed": "The run failed"}


async def graph(s: AsyncSession, run_id: str) -> tuple[list[Agent], list[AgentEdge]]:
    nodes = list((await s.scalars(
        select(Agent).where(Agent.run_id == run_id).order_by(Agent.started_at.asc().nulls_first(), Agent.id)
    )).all())
    edges = list((await s.scalars(select(AgentEdge).where(AgentEdge.run_id == run_id))).all())
    return nodes, edges


async def get(s: AsyncSession, aid: str) -> Agent | None:
    return await s.get(Agent, aid)


async def add(s: AsyncSession, data: dict) -> Agent:
    fields = {"started_at": ids.now_iso(), **{k: v for k, v in data.items() if k != "id"}}
    row = Agent(id=data.get("id") or ids.new_id("ag"), **fields)
    s.add(row)
    await s.flush()
    return row


async def update(s: AsyncSession, aid: str, **fields) -> None:
    row = await s.get(Agent, aid)
    if row:
        for k, v in fields.items():
            setattr(row, k, v)
        await s.flush()


async def close_open(s: AsyncSession, run_id: str, status: str) -> int:
    values: dict = {"status": status, "finished_at": func.coalesce(Agent.finished_at, ids.now_iso())}
    if status in _CLOSED_OUTCOMES:
        values["outcome"] = func.coalesce(Agent.outcome, _CLOSED_OUTCOMES[status])
    result = await s.execute(
        sql_update(Agent)
        .where(Agent.run_id == run_id, Agent.status.in_(("running", "waiting")))
        .values(**values)
    )
    await s.flush()
    return result.rowcount or 0


async def add_edge(s: AsyncSession, run_id: str, from_id: str, to_id: str) -> AgentEdge:
    row = AgentEdge(id=ids.new_id("edge"), run_id=run_id, from_id=from_id, to_id=to_id)
    s.add(row)
    await s.flush()
    return row
