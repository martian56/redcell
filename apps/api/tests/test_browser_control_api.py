"""Live browser control owner updates over WebSocket and login-scoped release on logout."""

import asyncio

from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine
from redcell_core.security import COOKIE_NAME
from starlette.websockets import WebSocketDisconnect


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


def _login_cookie(c: TestClient) -> str:
    c.cookies.clear()
    r = c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
    assert r.status_code == 200
    token = c.cookies.get(COOKIE_NAME)
    assert token
    c.cookies.clear()
    return token


def _cookie_header(token: str) -> dict[str, str]:
    return {"cookie": f"{COOKIE_NAME}={token}"}


def _create_session(c: TestClient, token: str, name: str) -> str:
    r = c.post(
        "/api/v1/sessions",
        json={"name": name, "client": "QA", "scope": ["*.t"], "targets": ["https://t"]},
        headers=_cookie_header(token),
    )
    assert r.status_code == 200
    return r.json()["id"]


def test_browser_control_ws_guards_auth_and_session():
    asyncio.run(_boot())
    with TestClient(app) as c:
        token = _login_cookie(c)
        sid = _create_session(c, token, "WS Guard")
        try:
            with c.websocket_connect(f"/api/v1/ws/browser/{sid}/control"):
                raise AssertionError("unauthenticated websocket should be rejected")
        except WebSocketDisconnect as exc:
            assert exc.code == 4401

        try:
            with c.websocket_connect(
                "/api/v1/ws/browser/missing-session/control",
                headers=_cookie_header(token),
            ):
                raise AssertionError("unknown session websocket should be rejected")
        except WebSocketDisconnect as exc:
            assert exc.code == 4404


def test_browser_control_ws_streams_initial_and_live_owner_changes():
    asyncio.run(_boot())
    with TestClient(app) as c:
        token = _login_cookie(c)
        sid = _create_session(c, token, "WS Stream")
        headers = _cookie_header(token)
        control_url = f"/api/v1/sessions/{sid}/browser/control"

        with c.websocket_connect(f"/api/v1/ws/browser/{sid}/control", headers=headers) as ws:
            assert ws.receive_json() == {"owner": "agent", "claim": None}

            r = c.post(control_url, json={"owner": "operator", "claim": "a"}, headers=headers)
            assert r.status_code == 200 and r.json()["owner"] == "operator"
            assert ws.receive_json() == {"owner": "operator", "claim": "a"}

            r = c.post(control_url, json={"owner": "operator", "claim": "b"}, headers=headers)
            assert r.status_code == 200 and r.json()["owner"] == "operator"
            assert ws.receive_json() == {"owner": "operator", "claim": "b"}

            r = c.post(control_url, json={"owner": "agent", "claim": "a", "ifHeld": True}, headers=headers)
            assert r.status_code == 200 and r.json()["owner"] == "operator"
            assert ws.receive_json() == {"owner": "operator", "claim": "b"}

            r = c.post(control_url, json={"owner": "agent", "claim": "b", "ifHeld": True}, headers=headers)
            assert r.status_code == 200 and r.json()["owner"] == "agent"
            assert ws.receive_json() == {"owner": "agent", "claim": None}


def test_logout_releases_browser_claims_for_ended_login_and_notifies_other_windows():
    asyncio.run(_boot())
    with TestClient(app) as c:
        token1 = _login_cookie(c)
        token2 = _login_cookie(c)
        assert token1 != token2
        h1 = _cookie_header(token1)
        h2 = _cookie_header(token2)

        sid1 = _create_session(c, token1, "Logout One")
        sid2 = _create_session(c, token1, "Logout Two")

        assert c.post(f"/api/v1/sessions/{sid1}/browser/control", json={"owner": "operator", "claim": "a1"}, headers=h1).json()["owner"] == "operator"
        assert c.post(f"/api/v1/sessions/{sid2}/browser/control", json={"owner": "operator", "claim": "a2"}, headers=h1).json()["owner"] == "operator"
        assert c.post(f"/api/v1/sessions/{sid2}/browser/control", json={"owner": "operator", "claim": "b2"}, headers=h2).json()["owner"] == "operator"

        with c.websocket_connect(f"/api/v1/ws/browser/{sid1}/control", headers=h2) as ws:
            assert ws.receive_json() == {"owner": "operator", "claim": "a1"}

            assert c.post("/api/v1/auth/logout", headers=h1).status_code == 200
            assert ws.receive_json() == {"owner": "agent", "claim": None}

        assert c.post(f"/api/v1/sessions/{sid1}/browser/start", headers=h2).json()["owner"] == "agent"
        assert c.post(f"/api/v1/sessions/{sid2}/browser/start", headers=h2).json()["owner"] == "operator"

        late = c.post(f"/api/v1/sessions/{sid1}/browser/control", json={"owner": "operator", "claim": "late"}, headers=h1)
        assert late.status_code == 200 and late.json()["owner"] == "agent"
        assert c.post(f"/api/v1/sessions/{sid1}/browser/start", headers=h2).json()["owner"] == "agent"
