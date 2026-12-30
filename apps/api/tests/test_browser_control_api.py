"""Live browser control owner updates over WebSocket and login-scoped release on logout."""

import asyncio

import pytest
import redis.asyncio as redis
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed, steer
from redcell_core.config import settings
from redcell_core.db import engine
from redcell_core.security import COOKIE_NAME
from starlette.websockets import WebSocketDisconnect


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _fresh_redis():
    steer._r = redis.from_url(settings.redis_url, decode_responses=True)


async def _cleanup():
    await steer._r.aclose()
    steer._r = redis.from_url(settings.redis_url, decode_responses=True)
    await engine.dispose()


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        try:
            yield c
        finally:
            c.portal.call(_cleanup)


def _login_cookie(c: TestClient) -> str:
    c.cookies.clear()
    r = c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
    assert r.status_code == 200, r.text
    token = c.cookies.get(COOKIE_NAME)
    assert token
    c.cookies.clear()
    return token


def _cookie_header(token: str) -> dict[str, str]:
    return {"cookie": f"{COOKIE_NAME}={token}"}


def _post_json(
    c: TestClient,
    url: str,
    headers: dict[str, str],
    payload: dict[str, object] | None = None,
) -> dict[str, object]:
    r = c.post(url, json=payload, headers=headers) if payload is not None else c.post(url, headers=headers)
    assert r.status_code == 200, f"{r.status_code}: {r.text}"
    return r.json()


def _create_session(c: TestClient, token: str, name: str) -> str:
    body = _post_json(
        c,
        "/api/v1/sessions",
        _cookie_header(token),
        {"name": name, "client": "QA", "scope": ["*.t"], "targets": ["https://t"]},
    )
    return str(body["id"])


def test_browser_control_ws_guards_auth_and_session(client: TestClient):
    token = _login_cookie(client)
    sid = _create_session(client, token, "WS Guard")
    try:
        with client.websocket_connect(f"/api/v1/ws/browser/{sid}/control"):
            raise AssertionError("unauthenticated websocket should be rejected")
    except WebSocketDisconnect as exc:
        assert exc.code == 4401

    try:
        with client.websocket_connect(
            "/api/v1/ws/browser/missing-session/control",
            headers=_cookie_header(token),
        ):
            raise AssertionError("unknown session websocket should be rejected")
    except WebSocketDisconnect as exc:
        assert exc.code == 4404


def test_browser_control_ws_streams_initial_and_live_owner_changes(client: TestClient):
    token = _login_cookie(client)
    sid = _create_session(client, token, "WS Stream")
    headers = _cookie_header(token)
    control_url = f"/api/v1/sessions/{sid}/browser/control"

    with client.websocket_connect(f"/api/v1/ws/browser/{sid}/control", headers=headers) as ws:
        assert ws.receive_json() == {"owner": "agent", "claim": None}

        assert _post_json(client, control_url, headers, {"owner": "operator", "claim": "a"})["owner"] == "operator"
        assert ws.receive_json() == {"owner": "operator", "claim": "a"}

        assert _post_json(client, control_url, headers, {"owner": "operator", "claim": "b"})["owner"] == "operator"
        assert ws.receive_json() == {"owner": "operator", "claim": "b"}

        assert _post_json(
            client, control_url, headers, {"owner": "agent", "claim": "a", "ifHeld": True},
        )["owner"] == "operator"
        assert ws.receive_json() == {"owner": "operator", "claim": "b"}

        assert _post_json(
            client, control_url, headers, {"owner": "agent", "claim": "b", "ifHeld": True},
        )["owner"] == "agent"
        assert ws.receive_json() == {"owner": "agent", "claim": None}


def test_logout_releases_browser_claims_for_ended_login_and_notifies_other_windows(client: TestClient):
    token1 = _login_cookie(client)
    token2 = _login_cookie(client)
    assert token1 != token2
    h1 = _cookie_header(token1)
    h2 = _cookie_header(token2)

    sid1 = _create_session(client, token1, "Logout One")
    sid2 = _create_session(client, token1, "Logout Two")

    assert _post_json(
        client, f"/api/v1/sessions/{sid1}/browser/control", h1, {"owner": "operator", "claim": "a1"},
    )["owner"] == "operator"
    assert _post_json(
        client, f"/api/v1/sessions/{sid2}/browser/control", h1, {"owner": "operator", "claim": "a2"},
    )["owner"] == "operator"
    assert _post_json(
        client, f"/api/v1/sessions/{sid2}/browser/control", h2, {"owner": "operator", "claim": "b2"},
    )["owner"] == "operator"

    with client.websocket_connect(f"/api/v1/ws/browser/{sid1}/control", headers=h2) as ws:
        assert ws.receive_json() == {"owner": "operator", "claim": "a1"}

        assert _post_json(client, "/api/v1/auth/logout", h1) == {"ok": True}
        assert ws.receive_json() == {"owner": "agent", "claim": None}

    assert _post_json(client, f"/api/v1/sessions/{sid1}/browser/start", h2)["owner"] == "agent"
    assert _post_json(client, f"/api/v1/sessions/{sid2}/browser/start", h2)["owner"] == "operator"

    assert _post_json(
        client, f"/api/v1/sessions/{sid1}/browser/control", h1, {"owner": "operator", "claim": "late"},
    )["owner"] == "agent"
    assert _post_json(client, f"/api/v1/sessions/{sid1}/browser/start", h2)["owner"] == "agent"
