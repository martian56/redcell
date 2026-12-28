from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import File
from . import ids


async def create(s: AsyncSession, data: dict) -> File:
    row = File(id=data.get("id") or ids.new_id("file"), created_at=ids.now_iso(),
               **{k: v for k, v in data.items() if k != "id"})
    s.add(row)
    await s.flush()
    return row


async def get(s: AsyncSession, fid: str) -> File | None:
    return await s.get(File, fid)


async def list_for_session(s: AsyncSession, sid: str, *, kind: str | None = None) -> list[File]:
    stmt = select(File).where(File.session_id == sid)
    if kind is not None:
        stmt = stmt.where(File.kind == kind)
    return list((await s.scalars(stmt.order_by(File.created_at.desc()))).all())


async def list_for_finding(s: AsyncSession, session_id: str, finding_id: str) -> list[File]:
    stmt = select(File).where(
        File.session_id == session_id, File.finding_id == finding_id,
    ).order_by(File.created_at.desc())
    return list((await s.scalars(stmt)).all())


async def find_artifact(s: AsyncSession, sid: str, filename: str) -> File | None:
    """Return a session's saved artifact by filename, if any (artifacts are unique
    per (session, filename) so saving the same name overwrites)."""
    stmt = select(File).where(
        File.session_id == sid, File.kind == "artifact", File.filename == filename,
    )
    return (await s.scalars(stmt)).first()


async def update(s: AsyncSession, fid: str, data: dict) -> File | None:
    row = await s.get(File, fid)
    if row is None:
        return None
    for k, v in data.items():
        setattr(row, k, v)
    await s.flush()
    return row


async def delete(s: AsyncSession, fid: str) -> bool:
    row = await s.get(File, fid)
    if not row:
        return False
    await s.delete(row)
    await s.flush()
    return True


async def shared_object(s: AsyncSession, row: File) -> bool:
    stmt = select(File.id).where(
        File.bucket == row.bucket, File.object_key == row.object_key,
        File.session_id.is_distinct_from(row.session_id),
    ).limit(1)
    return (await s.scalar(stmt)) is not None


async def find_by_key(s: AsyncSession, sid: str, bucket: str, key: str) -> File | None:
    stmt = select(File).where(File.session_id == sid, File.bucket == bucket, File.object_key == key)
    return (await s.scalars(stmt)).first()
