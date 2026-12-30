"""Logout answers in time and still finishes a slow browser control release."""

import asyncio

import jwt
from app.routers import auth
from fastapi import Response
from redcell_core import steer
from redcell_core.bus import browser_channel, bus
from redcell_core.config import settings


async def test_a_slow_release_does_not_hold_up_logout_and_still_reaches_open_panels(monkeypatch):
    token = jwt.encode({"sub": "admin", "jti": "login-slow"}, settings.jwt_secret, algorithm="HS256")
    redis_answers = asyncio.Event()
    published: list[tuple[str, dict[str, object]]] = []

    async def slow_release(login_id: str):
        assert login_id == "login-slow"
        await redis_answers.wait()
        return [("ses-slow", 4)]

    async def publish(channel: str, payload: dict[str, object]):
        published.append((channel, payload))

    monkeypatch.setattr(auth, "_LOGOUT_RELEASE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(steer, "release_browser_for_login_with_rev", slow_release)
    monkeypatch.setattr(bus, "publish_json", publish)

    response = Response()
    assert await asyncio.wait_for(auth.logout(response, token), timeout=2) == {"ok": True}
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert published == []

    pending = list(auth._logout_releases)
    assert len(pending) == 1
    redis_answers.set()
    await asyncio.wait_for(asyncio.gather(*pending), timeout=2)
    assert published == [(browser_channel("ses-slow"), {"owner": "agent", "claim": None, "rev": 4})]
