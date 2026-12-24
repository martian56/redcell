from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ContextCompaction
from . import ids


async def create(s: AsyncSession, data: dict) -> ContextCompaction:
    row = ContextCompaction(id=data.get("id") or ids.new_id("cmp"), ts=data.get("ts") or ids.now_iso(),
                            **{k: v for k, v in data.items() if k not in ("id", "ts")})
    s.add(row)
    await s.flush()
    return row


async def list_for_run(s: AsyncSession, run_id: str) -> list[ContextCompaction]:
    stmt = (select(ContextCompaction).where(ContextCompaction.run_id == run_id)
            .order_by(ContextCompaction.ts.asc(), ContextCompaction.id.asc()))
    return list((await s.scalars(stmt)).all())


async def last_for_agent(s: AsyncSession, agent_id: str) -> ContextCompaction | None:
    """The newest compaction of an agent that left something to read back."""
    stmt = (select(ContextCompaction)
            .where(ContextCompaction.agent_id == agent_id, ContextCompaction.method != "clip")
            .order_by(ContextCompaction.ts.desc(), ContextCompaction.id.desc()).limit(1))
    return (await s.scalars(stmt)).first()
