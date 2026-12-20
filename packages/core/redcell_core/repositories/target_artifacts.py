from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import TargetArtifact
from . import ids

PRESENT = "present"
REMOVED = "removed"
LEFT = "left"
STATUSES = (PRESENT, REMOVED, LEFT)
KINDS = ("file", "account", "service", "config", "other")


async def list_for_session(s: AsyncSession, sid: str, *, statuses: tuple[str, ...] | None = None) -> list[TargetArtifact]:
    stmt = select(TargetArtifact).where(TargetArtifact.session_id == sid)
    if statuses:
        stmt = stmt.where(TargetArtifact.status.in_(statuses))
    return list((await s.scalars(stmt.order_by(TargetArtifact.created_at.asc()))).all())


async def outstanding(s: AsyncSession, sid: str) -> list[TargetArtifact]:
    return await list_for_session(s, sid, statuses=(PRESENT, LEFT))


async def get(s: AsyncSession, sid: str, aid: str) -> TargetArtifact | None:
    row = await s.get(TargetArtifact, aid)
    return row if row is not None and row.session_id == sid else None


async def find_open(s: AsyncSession, sid: str, host: str, location: str) -> TargetArtifact | None:
    stmt = select(TargetArtifact).where(
        TargetArtifact.session_id == sid, TargetArtifact.host == host,
        TargetArtifact.location == location, TargetArtifact.status.in_((PRESENT, LEFT)),
    ).limit(1)
    return await s.scalar(stmt)


async def create(s: AsyncSession, data: dict) -> TargetArtifact:
    row = TargetArtifact(id=data.get("id") or ids.new_id("ta"), created_at=data.get("created_at") or ids.now_iso(),
                         **{k: v for k, v in data.items() if k not in ("id", "created_at")})
    s.add(row)
    await s.flush()
    return row


async def set_status(s: AsyncSession, row: TargetArtifact, status: str, note: str | None = None) -> TargetArtifact:
    if status not in STATUSES:
        raise ValueError(f"invalid status: {status}")
    row.status = status
    if note is not None:
        row.note = note
    row.removed_at = ids.now_iso() if status == REMOVED else None
    await s.flush()
    return row
