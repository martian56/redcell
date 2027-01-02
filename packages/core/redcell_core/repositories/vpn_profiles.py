from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..crypto import decrypt, encrypt
from ..models import Session, VpnProfile
from . import ids


async def list_all(s: AsyncSession, *, kind: str | None = None, status: str | None = None,
                   q: str | None = None, limit: int | None = None, offset: int = 0) -> list[VpnProfile]:
    from ._query import paginate, search
    stmt = select(VpnProfile)
    if kind:
        stmt = stmt.where(VpnProfile.kind == kind)
    if status:
        stmt = stmt.where(VpnProfile.status == status)
    stmt = search(stmt, q, [VpnProfile.name])
    stmt = paginate(stmt.order_by(VpnProfile.created_at.desc()), limit, offset)
    return list((await s.scalars(stmt)).all())


async def get(s: AsyncSession, vid: str) -> VpnProfile | None:
    return await s.get(VpnProfile, vid)


async def create(s: AsyncSession, *, name: str, kind: str, config: str, summary: dict,
                 username: str | None = None, password: str | None = None) -> VpnProfile:
    row = VpnProfile(id=ids.new_id("vpn"), created_at=ids.now_iso(), name=name, kind=kind,
                     config_ref=encrypt(config), username=username or None,
                     secret_ref=encrypt(password) or None, summary=summary, status="unchecked")
    s.add(row)
    await s.flush()
    return row


async def update(s: AsyncSession, vid: str, data: dict, *, config: str | None = None,
                 password: str | None = None) -> VpnProfile | None:
    row = await s.get(VpnProfile, vid)
    if not row:
        return None
    for k, v in data.items():
        setattr(row, k, v)
    if config is not None:
        row.config_ref = encrypt(config)
    if password:
        row.secret_ref = encrypt(password)
    await s.flush()
    return row


async def delete(s: AsyncSession, vid: str) -> bool:
    row = await s.get(VpnProfile, vid)
    if not row:
        return False
    await s.delete(row)
    await s.flush()
    return True


async def secrets(s: AsyncSession, vid: str) -> tuple[str, str]:
    row = await s.get(VpnProfile, vid)
    if row is None:
        return "", ""
    return decrypt(row.config_ref), decrypt(row.secret_ref)


async def sessions_using(s: AsyncSession, vid: str) -> int:
    stmt = select(func.count()).select_from(Session).where(Session.vpn_profile_id == vid)
    return int((await s.scalar(stmt)) or 0)


async def session_counts(s: AsyncSession, vids: list[str]) -> dict[str, int]:
    stmt = (select(Session.vpn_profile_id, func.count())
            .where(Session.vpn_profile_id.in_(vids)).group_by(Session.vpn_profile_id))
    return {vid: int(n) for vid, n in (await s.execute(stmt)).all()}


async def connected_sessions(s: AsyncSession, vids: list[str]) -> dict[str, list[dict]]:
    profile_id = Session.vpn_state["profile_id"].astext
    stmt = (select(profile_id, Session.id, Session.name, Session.vpn_state)
            .where(profile_id.in_(vids), Session.vpn_state["status"].astext == "connected")
            .order_by(Session.created_at.desc()))
    out: dict[str, list[dict]] = {}
    for vid, sid, name, state in (await s.execute(stmt)).all():
        out.setdefault(vid, []).append({"id": sid, "name": name, "tunnel_ip": state.get("tunnel_ip"),
                                        "routes": state.get("routes") or []})
    return out


async def record_status(s: AsyncSession, vid: str, *, status: str, error: str | None = None,
                        tunnel_ip: str | None = None, routes: list | None = None) -> None:
    row = await s.get(VpnProfile, vid)
    if row is None:
        return
    row.status = status
    row.last_check = ids.now_iso()
    row.last_error = error
    if tunnel_ip is not None or status != "connected":
        row.tunnel_ip = tunnel_ip
    if routes is not None:
        row.routes = routes
    await s.flush()
