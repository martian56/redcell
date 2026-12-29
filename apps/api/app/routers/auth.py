"""Auth endpoints."""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from redcell_core import steer
from redcell_core.bus import browser_channel, bus
from redcell_core.config import settings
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
        for sid in await steer.release_browser_for_login(login_id):
            with contextlib.suppress(Exception):
                await bus.publish_json(browser_channel(sid), {"owner": "agent", "claim": None})
    clear_cookie(response)
    return {"ok": True}
