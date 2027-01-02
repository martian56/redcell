from __future__ import annotations

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from redcell_core import vpn as vpn_config
from redcell_core.engine import vpn as vpn_engine
from redcell_core.repositories import notifications as notifications_repo
from redcell_core.repositories import servers as servers_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.repositories import vpn_profiles as vpn_repo
from redcell_core.schemas import (
    CreateVpnProfileInput,
    ExecutionSettings,
    UpdateVpnProfileInput,
    VpnConnectedSession,
    VpnProfile,
    VpnTestInput,
    VpnTestResult,
)
from redcell_core.security import current_user
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import ListParams, db, list_params

router = APIRouter(tags=["vpn"], dependencies=[Depends(current_user)])


async def _schemas(s: AsyncSession, rows: list) -> list[VpnProfile]:
    vids = [row.id for row in rows]
    counts = await vpn_repo.session_counts(s, vids)
    connected = await vpn_repo.connected_sessions(s, vids)
    profiles = []
    for row in rows:
        out = VpnProfile.model_validate(row)
        out.has_password = bool(row.secret_ref)
        out.sessions = counts.get(row.id, 0)
        out.connected_sessions = [VpnConnectedSession(**c) for c in connected.get(row.id, [])]
        profiles.append(out)
    return profiles


async def _schema(s: AsyncSession, row) -> VpnProfile:
    return (await _schemas(s, [row]))[0]


async def _get(s: AsyncSession, vid: str):
    row = await vpn_repo.get(s, vid)
    if row is None:
        raise HTTPException(404, "VPN profile not found")
    return row


def _parse(config: str, kind: str | None, username: str | None, password: str | None):
    try:
        return vpn_config.parse(config, kind, username=username, password=password)
    except vpn_config.VpnConfigError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/vpn-profiles", response_model=list[VpnProfile])
async def list_profiles(s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                        kind: str | None = Query(None), status: str | None = Query(None)) -> list[VpnProfile]:
    rows = await vpn_repo.list_all(s, kind=kind, status=status, q=p.q, limit=p.limit, offset=p.offset)
    return await _schemas(s, rows)


@router.get("/vpn-profiles/{vid}", response_model=VpnProfile)
async def get_profile(vid: str, s: AsyncSession = Depends(db)) -> VpnProfile:
    return await _schema(s, await _get(s, vid))


@router.post("/vpn-profiles", response_model=VpnProfile)
async def create_profile(body: CreateVpnProfileInput, s: AsyncSession = Depends(db)) -> VpnProfile:
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Give the VPN profile a name.")
    parsed = _parse(body.config, body.kind, (body.username or "").strip() or None, body.password or None)
    username = parsed.username if parsed.kind == vpn_config.OPENVPN else None
    password = parsed.password if parsed.kind == vpn_config.OPENVPN else None
    row = await vpn_repo.create(s, name=name, kind=parsed.kind, config=parsed.config, summary=parsed.summary,
                                username=username, password=password)
    return await _schema(s, row)


@router.patch("/vpn-profiles/{vid}", response_model=VpnProfile)
async def update_profile(vid: str, body: UpdateVpnProfileInput, s: AsyncSession = Depends(db)) -> VpnProfile:
    row = await _get(s, vid)
    data: dict = {}
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(422, "Give the VPN profile a name.")
        data["name"] = body.name.strip()
    config = None
    is_ovpn = row.kind == vpn_config.OPENVPN
    password = (body.password or None) if is_ovpn else None
    if body.username is not None and is_ovpn:
        data["username"] = body.username.strip() or None
    if body.config is not None:
        stored_pw = None
        if is_ovpn:
            try:
                stored_pw = (await vpn_repo.secrets(s, vid))[1] or None
            except InvalidToken:
                data["secret_ref"] = None
        user = data.get("username", row.username) if is_ovpn else None
        parsed = _parse(body.config, row.kind, user, password or stored_pw)
        config = parsed.config
        data["summary"] = parsed.summary
        if is_ovpn:
            data["username"] = parsed.username
            if parsed.password and parsed.password != stored_pw:
                password = parsed.password
    elif is_ovpn and (row.summary or {}).get("needs_credentials") and "username" in data and not data["username"]:
        raise HTTPException(422, "This config asks for a username and password. Keep a username.")
    if config is not None or password or {k for k in data if k != "name"}:
        data.update({"status": "unchecked", "last_error": None, "tunnel_ip": None, "routes": None})
    updated = await vpn_repo.update(s, vid, data, config=config, password=password)
    return await _schema(s, updated)


@router.delete("/vpn-profiles/{vid}", status_code=204)
async def remove_profile(vid: str, s: AsyncSession = Depends(db)) -> None:
    await _get(s, vid)
    used = await vpn_repo.sessions_using(s, vid)
    if used:
        noun = "session uses" if used == 1 else "sessions use"
        raise HTTPException(409, f"{used} {noun} this VPN profile. Pick another VPN for them first.")
    await vpn_repo.delete(s, vid)


@router.post("/vpn-profiles/{vid}/test", response_model=VpnTestResult)
async def test_profile(vid: str, body: VpnTestInput | None = Body(None),
                       s: AsyncSession = Depends(db)) -> VpnTestResult:
    row = await _get(s, vid)
    server = secret = None
    server_id = body.server_id if body else None
    if server_id:
        server = await servers_repo.get(s, server_id)
        if server is None:
            raise HTTPException(404, "server not found")
        secret = await servers_repo.get_secret(s, server_id)
    cfg = await settings_repo.get(s)
    exec_cfg = ExecutionSettings(**cfg.execution) if cfg.execution else ExecutionSettings()
    config, password = await vpn_repo.secrets(s, vid)
    spec = vpn_engine.VpnSpec(profile_id=row.id, name=row.name, kind=row.kind, config=config,
                              username=row.username, password=password or None, summary=dict(row.summary or {}))
    result = await vpn_engine.test_profile(spec, image=exec_cfg.docker_image, server=server, server_secret=secret)
    ok = bool(result.get("ok"))
    await vpn_repo.record_status(s, vid, status="connected" if ok else "failed",
                                 error=None if ok else result.get("error"),
                                 tunnel_ip=result.get("tunnel_ip"), routes=result.get("routes"))
    if not ok:
        await notifications_repo.notify(s, kind="infra", title="VPN test failed",
                                        body=f"{row.name} did not connect.", link=f"vpn/{vid}")
    return VpnTestResult(ok=ok, status="connected" if ok else "failed", interface=result.get("interface"),
                         tunnel_ip=result.get("tunnel_ip"), routes=result.get("routes") or [],
                         output=result.get("output", ""), error=None if ok else result.get("error"))
