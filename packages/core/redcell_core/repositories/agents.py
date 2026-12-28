from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Agent, AgentEdge
from . import ids

STOPPED_EARLY = "Stopped before it finished"
LOST = "Did not finish before the run stopped"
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


async def book_usage(s: AsyncSession, aid: str, *, input_tokens: int = 0, output_tokens: int = 0,
                     cost_usd: float = 0.0, compactions: int = 0, context: dict | None = None) -> Agent | None:
    """Add what one model call used to an agent, and set how full its context is when `context` is given."""
    values: dict = {
        "input_tokens": Agent.input_tokens + input_tokens,
        "output_tokens": Agent.output_tokens + output_tokens,
        "cost_usd": Agent.cost_usd + cost_usd,
        "compactions": Agent.compactions + compactions,
    }
    if context:
        values.update({"context_tokens": context["tokens"], "context_window": context.get("window"),
                       "context_estimated": bool(context.get("estimated"))})
        if context.get("model"):
            values["model"] = context["model"]
    await s.execute(sql_update(Agent).where(Agent.id == aid).values(**values))
    row = await s.get(Agent, aid)
    if row is not None:
        await s.refresh(row)
    return row


async def root(s: AsyncSession, run_id: str) -> Agent | None:
    stmt = (select(Agent).where(Agent.run_id == run_id, Agent.role == "root")
            .order_by(Agent.started_at.asc().nulls_first(), Agent.id).limit(1))
    return (await s.scalars(stmt)).first()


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


async def unreported(s: AsyncSession, run_id: str) -> list[Agent]:
    """Executors that ended with their run instead of finishing, and that nobody was told about yet."""
    stmt = (select(Agent)
            .where(Agent.run_id == run_id, Agent.role == "executor",
                   or_(Agent.status.in_(("running", "waiting")),
                       Agent.outcome.in_((STOPPED_EARLY, *_CLOSED_OUTCOMES.values()))))
            .order_by(Agent.started_at.asc().nulls_first(), Agent.id))
    return list((await s.scalars(stmt)).all())


async def close_unreported(s: AsyncSession, row: Agent, outcome: str = LOST) -> None:
    """Close a lost executor. With the outcome STOPPED_EARLY the next start of the run still finds it."""
    if row.status in ("running", "waiting"):
        row.status = "idle"
    row.finished_at = row.finished_at or ids.now_iso()
    row.outcome = outcome
    await s.flush()


async def add_edge(s: AsyncSession, run_id: str, from_id: str, to_id: str) -> AgentEdge:
    row = AgentEdge(id=ids.new_id("edge"), run_id=run_id, from_id=from_id, to_id=to_id)
    s.add(row)
    await s.flush()
    return row
