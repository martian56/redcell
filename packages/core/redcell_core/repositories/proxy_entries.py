from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ProxyEntry
from . import ids


async def list_for_session(s: AsyncSession, sid: str, *, method: str | None = None,
                           q: str | None = None, limit: int | None = None, offset: int = 0) -> list[ProxyEntry]:
    from ._query import paginate, search
    stmt = select(ProxyEntry).where(ProxyEntry.session_id == sid)
    if method:
        stmt = stmt.where(ProxyEntry.method == method)
    stmt = search(stmt, q, [ProxyEntry.url])
    stmt = paginate(stmt.order_by(ProxyEntry.ts.desc()), limit, offset)
    return list((await s.scalars(stmt)).all())


async def add_capped(s: AsyncSession, sid: str, data: dict, cap: int = 200) -> ProxyEntry:
    row = ProxyEntry(id=ids.new_id("px"), session_id=sid, ts=data.get("ts") or ids.now_iso(),
                     **{k: v for k, v in data.items() if k not in ("ts",)})
    s.add(row)
    await s.flush()
    keep = (await s.scalars(
        select(ProxyEntry.id).where(ProxyEntry.session_id == sid)
        .order_by(ProxyEntry.ts.desc()).limit(cap))).all()
    await s.execute(
        ProxyEntry.__table__.delete().where(
            ProxyEntry.session_id == sid, ProxyEntry.id.notin_(keep)))
    return row


async def create_full(s: AsyncSession, sid: str, data: dict) -> ProxyEntry:
    row = ProxyEntry(id=ids.new_id("px"), session_id=sid, ts=data.get("ts") or ids.now_iso(),
                     **{k: v for k, v in data.items() if k not in ("ts",)})
    s.add(row)
    await s.flush()
    return row


async def bind_to_finding(s: AsyncSession, entry_ids: list[str], finding_id: str) -> int:
    count = 0
    for eid in entry_ids:
        row = await s.get(ProxyEntry, eid)
        if row is not None:
            row.finding_id = finding_id
            count += 1
    await s.flush()
    return count


async def for_finding(s: AsyncSession, finding_id: str) -> list[ProxyEntry]:
    stmt = select(ProxyEntry).where(ProxyEntry.finding_id == finding_id).order_by(ProxyEntry.ts.desc())
    return list((await s.scalars(stmt)).all())


async def recent_for_host(s: AsyncSession, session_id: str, host: str, *, limit: int = 20,
                          unbound_only: bool = False) -> list[ProxyEntry]:
    stmt = select(ProxyEntry).where(ProxyEntry.session_id == session_id, ProxyEntry.url.ilike(f"%{host}%"))
    if unbound_only:
        stmt = stmt.where(ProxyEntry.finding_id.is_(None))
    stmt = stmt.order_by(ProxyEntry.ts.desc()).limit(limit)
    return list((await s.scalars(stmt)).all())
