from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import SystemUpdate
from . import ids

RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
UNCONFIRMED = "unconfirmed"


async def create(s: AsyncSession, *, from_version: str, to_version: str, started_by: str) -> SystemUpdate:
    row = SystemUpdate(
        id=ids.new_id("upd"),
        from_version=from_version,
        to_version=to_version,
        started_by=started_by,
        status=RUNNING,
        error=None,
        steps=[],
        started_at=ids.now_iso(),
        finished_at=None,
    )
    s.add(row)
    await s.flush()
    return row


async def get(s: AsyncSession, update_id: str) -> SystemUpdate | None:
    return await s.get(SystemUpdate, update_id)


async def running(s: AsyncSession) -> SystemUpdate | None:
    stmt = (select(SystemUpdate).where(SystemUpdate.status == RUNNING)
            .order_by(SystemUpdate.started_at.desc()).limit(1))
    return await s.scalar(stmt)


async def latest(s: AsyncSession) -> SystemUpdate | None:
    return await s.scalar(select(SystemUpdate).order_by(SystemUpdate.started_at.desc()).limit(1))


async def list_recent(s: AsyncSession, limit: int = 50) -> list[SystemUpdate]:
    rows = await s.scalars(select(SystemUpdate).order_by(SystemUpdate.started_at.desc()).limit(limit))
    return list(rows.all())


async def finish(s: AsyncSession, row: SystemUpdate, *, status: str, error: str | None = None,
                 steps: list | None = None) -> SystemUpdate:
    row.status = status
    row.error = error
    if steps is not None:
        row.steps = steps
    row.finished_at = ids.now_iso()
    await s.flush()
    return row
