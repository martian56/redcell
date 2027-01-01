from __future__ import annotations

from sqlalchemy import func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from ..crypto import decrypt, encrypt
from ..models import Run, Server, Session, SessionServer
from . import ids
from .runs import LIVE_STATUSES


async def list_all(s: AsyncSession, *, status: str | None = None, q: str | None = None,
                   limit: int | None = None, offset: int = 0) -> list[Server]:
    from ._query import paginate, search
    stmt = select(Server)
    if status:
        stmt = stmt.where(Server.status == status)
    stmt = search(stmt, q, [Server.name, Server.host, Server.region])
    stmt = paginate(stmt.order_by(Server.created_at.desc()), limit, offset)
    return list((await s.scalars(stmt)).all())


async def get(s: AsyncSession, sid: str) -> Server | None:
    return await s.get(Server, sid)


async def create(s: AsyncSession, data: dict, secret_plain: str | None = None) -> Server:
    row = Server(id=data.get("id") or ids.new_id("srv"), created_at=ids.now_iso(),
                 secret_ref=encrypt(secret_plain), **{k: v for k, v in data.items() if k != "id"})
    s.add(row)
    await s.flush()
    return row


async def update(s: AsyncSession, sid: str, data: dict, secret_plain: str | None = None) -> Server | None:
    row = await s.get(Server, sid)
    if not row:
        return None
    for k, v in data.items():
        setattr(row, k, v)
    if secret_plain:
        row.secret_ref = encrypt(secret_plain)
    await s.flush()
    return row


async def sessions_using(s: AsyncSession, sid: str) -> int:
    attached = select(SessionServer.session_id).where(SessionServer.server_id == sid)
    stmt = select(func.count()).select_from(Session).where(or_(Session.server_id == sid, Session.id.in_(attached)))
    return int((await s.scalar(stmt)) or 0)


async def running_sessions(s: AsyncSession, sids: list[str]) -> dict[str, int]:
    used = union(
        select(Session.server_id, Session.id.label("session_id")).where(Session.server_id.in_(sids)),
        select(SessionServer.server_id, SessionServer.session_id).where(SessionServer.server_id.in_(sids)),
    ).subquery()
    live = select(Run.session_id).where(Run.status.in_(LIVE_STATUSES))
    stmt = (select(used.c.server_id, func.count()).where(used.c.session_id.in_(live))
            .group_by(used.c.server_id))
    return {sid: count for sid, count in (await s.execute(stmt)).all()}


async def delete(s: AsyncSession, sid: str) -> bool:
    row = await s.get(Server, sid)
    if not row:
        return False
    await s.delete(row)
    await s.flush()
    return True


async def get_secret(s: AsyncSession, sid: str) -> str:
    row = await s.get(Server, sid)
    return decrypt(row.secret_ref) if row else ""
