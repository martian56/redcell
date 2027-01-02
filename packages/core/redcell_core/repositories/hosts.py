from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Host
from . import ids


async def list_for_session(s: AsyncSession, sid: str, *, q: str | None = None,
                           source: str | None = None, limit: int | None = None,
                           offset: int = 0) -> list[Host]:
    from ._query import paginate, search
    stmt = select(Host).where(Host.session_id == sid)
    if source:
        stmt = stmt.where(Host.source == source)
    stmt = search(stmt, q, [Host.host, Host.ip])
    stmt = paginate(stmt.order_by(Host.host, Host.id), limit, offset)
    return list((await s.scalars(stmt)).all())


async def lock_session(s: AsyncSession, session_id: str) -> None:
    """Hold off other recordings of hosts in this session until the transaction ends."""
    await s.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"hosts:{session_id}"))))


async def known_ips(s: AsyncSession, session_id: str, ips: list[str]) -> set[str]:
    stmt = (select(Host.ip)
            .where(Host.session_id == session_id, Host.ip.in_(ips))
            .distinct())
    return set((await s.scalars(stmt)).all())


async def find_by_hostname(s: AsyncSession, session_id: str, hostname: str) -> Host | None:
    stmt = select(Host).where(
        Host.session_id == session_id,
        (Host.host == hostname) | (Host.ip == hostname),
    ).limit(1)
    return (await s.scalars(stmt)).first()


async def create(s: AsyncSession, data: dict) -> Host:
    row = Host(id=data.get("id") or ids.new_id("h"), **{k: v for k, v in data.items() if k != "id"})
    s.add(row)
    await s.flush()
    return row
