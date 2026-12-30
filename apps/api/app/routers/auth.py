"""Auth endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from redcell_core import steer
from redcell_core.bus import browser_channel, bus
from redcell_core.config import settings
from redcell_core.logs import get_logger
from redcell_core.repositories import users as users_repo
from redcell_core.schemas import FirstRun, LoginInput, User
from redcell_core.security import (
    clear_cookie,
    current_user,
    issue_cookie,
    login_id_from_token,
    verify_password,
)
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db
from ..ratelimit import rate_limit

router = APIRouter(tags=["auth"])

_LOGOUT_RELEASE_TIMEOUT_S = 3.0
_LOGOUT_PUBLISH_TIMEOUT_S = 1.0
_LOGOUT_PUBLISH_ATTEMPTS = 3
_logout_releases: set[asyncio.Task[None]] = set()


async def _publish_browser_release(sid: str, rev: int) -> None:
    payload = {"owner": "agent", "claim": None, "rev": rev}
    for attempt in range(1, _LOGOUT_PUBLISH_ATTEMPTS + 1):
        try:
            async with asyncio.timeout(_LOGOUT_PUBLISH_TIMEOUT_S):
                await bus.publish_json(browser_channel(sid), payload)
            return
        except Exception:
            if attempt == _LOGOUT_PUBLISH_ATTEMPTS:
                get_logger("api.auth").warning(
                    "could not publish browser release for session %s rev %s after %d attempts",
                    sid,
                    rev,
                    _LOGOUT_PUBLISH_ATTEMPTS,
                    exc_info=True,
                )


async def _release_browser_control(login_id: str) -> None:
    try:
        for sid, rev in await steer.release_browser_for_login_with_rev(login_id):
            await _publish_browser_release(sid, rev)
    except Exception:
        get_logger("api.auth").warning(
            "could not release browser control for login %s on logout",
            login_id,
            exc_info=True,
        )


@router.get("/auth/first-run", response_model=FirstRun)
async def first_run() -> FirstRun:
    hint = "admin / admin" if (settings.admin_username == "admin" and settings.admin_password == "admin") else None
    return FirstRun(needs_setup=False, admin_password_hint=hint)


@router.post("/auth/login", response_model=User, dependencies=[Depends(rate_limit("login", 10, 60))])
async def login(body: LoginInput, response: Response, s: AsyncSession = Depends(db)) -> User:
    user = await users_repo.get_by_username(s, body.username)
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="invalid credentials")
    issue_cookie(response, user.username, user.role)
    return User(id=user.id, username=user.username, role=user.role)


@router.get("/auth/me", response_model=User)
async def me(user: User = Depends(current_user)) -> User:
    return user


@router.post("/auth/logout")
async def logout(
    response: Response,
    rc_session: str | None = Cookie(default=None),
) -> dict[str, bool]:
    login_id = login_id_from_token(rc_session, allow_expired=True)
    if login_id:
        release = asyncio.create_task(_release_browser_control(login_id))
        _logout_releases.add(release)
        release.add_done_callback(_logout_releases.discard)
        await asyncio.wait({release}, timeout=_LOGOUT_RELEASE_TIMEOUT_S)
    clear_cookie(response)
    return {"ok": True}
