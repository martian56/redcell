"""Live browser control owner updates over WebSocket and login-scoped release on logout."""

import asyncio

import pytest
import redis.asyncio as redis
from app.main import app
from app.routers import auth as auth_router
from app.routers import ws as ws_router
from fastapi.testclient import TestClient
from redcell_core import seed, steer
from redcell_core.bus import bus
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
        assert ws.receive_json() == {"owner": "agent", "claim": None, "rev": 0}

        assert _post_json(client, control_url, headers, {"owner": "operator", "claim": "a"}) == {
            "owner": "operator", "claim": "a", "rev": 1,
        }
        assert ws.receive_json() == {"owner": "operator", "claim": "a", "rev": 1}

        assert _post_json(client, control_url, headers, {"owner": "operator", "claim": "b"}) == {
            "owner": "operator", "claim": "b", "rev": 2,
        }
        assert ws.receive_json() == {"owner": "operator", "claim": "b", "rev": 2}

        assert _post_json(
            client, control_url, headers, {"owner": "agent", "claim": "a", "ifHeld": True},
        ) == {"owner": "operator", "claim": "b", "rev": 2}
        assert ws.receive_json() == {"owner": "operator", "claim": "b", "rev": 2}

        assert _post_json(
            client, control_url, headers, {"owner": "agent", "claim": "b", "ifHeld": True},
        ) == {"owner": "agent", "claim": None, "rev": 3}
        assert ws.receive_json() == {"owner": "agent", "claim": None, "rev": 3}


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
    ) == {"owner": "operator", "claim": "a1", "rev": 1}
    assert _post_json(
        client, f"/api/v1/sessions/{sid2}/browser/control", h1, {"owner": "operator", "claim": "a2"},
    ) == {"owner": "operator", "claim": "a2", "rev": 1}
    assert _post_json(
        client, f"/api/v1/sessions/{sid2}/browser/control", h2, {"owner": "operator", "claim": "b2"},
    ) == {"owner": "operator", "claim": "b2", "rev": 2}

    with client.websocket_connect(f"/api/v1/ws/browser/{sid1}/control", headers=h2) as ws:
        assert ws.receive_json() == {"owner": "operator", "claim": "a1", "rev": 1}

        assert _post_json(client, "/api/v1/auth/logout", h1) == {"ok": True}
        assert ws.receive_json() == {"owner": "agent", "claim": None, "rev": 2}

    assert _post_json(client, f"/api/v1/sessions/{sid1}/browser/start", h2)["owner"] == "agent"
    assert _post_json(client, f"/api/v1/sessions/{sid2}/browser/start", h2)["owner"] == "operator"

    assert _post_json(
        client, f"/api/v1/sessions/{sid1}/browser/control", h1, {"owner": "operator", "claim": "late"},
    ) == {"owner": "agent", "claim": None, "rev": 2}
    assert _post_json(client, f"/api/v1/sessions/{sid1}/browser/start", h2)["owner"] == "agent"


def test_logout_clears_cookie_promptly_when_redis_cleanup_stalls(client: TestClient, monkeypatch):
    token = _login_cookie(client)

    async def stalled_release(_login_id: str):
        await asyncio.sleep(5.0)
        return []

    monkeypatch.setattr(auth_router, "_LOGOUT_RELEASE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(steer, "release_browser_for_login_with_rev", stalled_release)

    r = client.post("/api/v1/auth/logout", headers=_cookie_header(token))
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    set_cookie = r.headers.get("set-cookie", "")
    assert COOKIE_NAME in set_cookie
    assert ("Max-Age=0" in set_cookie) or ("max-age=0" in set_cookie)


def test_logout_retries_failed_publish_json(client: TestClient, monkeypatch):
    token = _login_cookie(client)
    calls: list[tuple[str, dict[str, object]]] = []

    async def release_one(_login_id: str):
        return [("ses-retry", 7)]

    async def flaky_publish(channel: str, payload: dict[str, object]):
        calls.append((channel, payload))
        if len(calls) < 3:
            raise ConnectionError("pubsub hiccup")

    monkeypatch.setattr(steer, "release_browser_for_login_with_rev", release_one)
    monkeypatch.setattr(bus, "publish_json", flaky_publish)

    r = client.post("/api/v1/auth/logout", headers=_cookie_header(token))
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert len(calls) == 3
    assert all(payload == {"owner": "agent", "claim": None, "rev": 7} for _, payload in calls)


async def test_forward_browser_control_skips_stale_revs_and_forwards_unversioned(monkeypatch):
    sent: list[str] = []
    closed: list[int] = []
    finished = asyncio.Event()

    class _FakeWs:
        async def send_text(self, text: str) -> None:
            sent.append(text)
            if len(sent) == 3:
                finished.set()

        async def close(self, code: int = 1000) -> None:
            closed.append(code)

    async def fake_subscribe(_channel: str, ready=None):
        yield '{"owner":"operator","claim":"b","rev":2}'
        yield '{"owner":"operator","claim":"a","rev":1}'
        yield '{"owner":"operator","claim":"b","rev":2}'
        yield '{"owner":"agent","claim":null}'
        yield '{"owner":"agent","claim":null,"rev":3}'
        yield '{"owner":"operator","claim":"stale","rev":1}'
        if ready is not None:
            ready.set()
        await finished.wait()

    async def fake_snapshot(_session_id: str):
        return ("operator", "b", 2)

    monkeypatch.setattr(bus, "subscribe", fake_subscribe)
    monkeypatch.setattr(steer, "get_browser_state_snapshot", fake_snapshot)

    await ws_router._forward_browser_control(_FakeWs(), "ses-x")
    assert closed == []
    assert sent == [
        '{"owner": "operator", "claim": "b", "rev": 2}',
        '{"owner":"agent","claim":null}',
        '{"owner":"agent","claim":null,"rev":3}',
    ]


def test_browser_control_ws_closes_1011_on_snapshot_read_failure(client: TestClient, monkeypatch):
    token = _login_cookie(client)
    sid = _create_session(client, token, "WS Snapshot Down")

    async def fail_snapshot(_session_id: str):
        return None

    monkeypatch.setattr(steer, "get_browser_state_snapshot", fail_snapshot)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/api/v1/ws/browser/{sid}/control",
            headers=_cookie_header(token),
        ) as ws:
            ws.receive_json()
    assert exc_info.value.code == 1011
