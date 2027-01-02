"""Every WebSocket endpoint accepts the console's own origins only."""

import re

import jwt
import pytest
from app.main import create_app
from app.routers import ws as ws_router
from fastapi.testclient import TestClient
from redcell_core.config import settings
from redcell_core.security import COOKIE_NAME
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect

HOST = "ws://10.0.0.5"
CHAT = f"{HOST}/api/v1/ws/chat/run-1?ready=1"


def _socket_paths(routes) -> list[str]:
    paths = []
    for route in routes:
        if isinstance(route, WebSocketRoute):
            paths.append(re.sub(r"\{[^}]+\}", "x-1", route.path))
    return paths


SOCKETS = [settings.api_prefix + path for path in _socket_paths(ws_router.router.routes)]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "k" * 32)
    monkeypatch.setattr(settings, "cors_origins", "https://console.example.com, http://localhost:5183/")

    async def relay(ws, *_args):
        await ws.send_text("open")

    monkeypatch.setattr(ws_router, "_pump", relay)
    token = jwt.encode({"sub": "admin"}, settings.jwt_secret, algorithm="HS256")
    return TestClient(create_app(), cookies={COOKIE_NAME: token})


def _opens(client, headers) -> bool:
    try:
        with client.websocket_connect(CHAT, headers=headers) as sock:
            return sock.receive_text() == "open"
    except WebSocketDisconnect as e:
        assert e.code == 4403
        return False


def test_the_list_covers_every_socket():
    assert len(SOCKETS) >= 8
    assert any(path.endswith("/control") for path in SOCKETS)


@pytest.mark.parametrize("path", SOCKETS)
def test_every_socket_refuses_another_origin(client, path):
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect(HOST + path, headers={"origin": "http://10.0.0.5:8081"}):
            pass
    assert refused.value.code == 4403


@pytest.mark.parametrize("origin", [
    "https://console.example.com",
    "HTTPS://Console.Example.com",
    "http://localhost:5183",
    "http://10.0.0.5",
])
def test_console_origins_connect(client, origin):
    assert _opens(client, {"origin": origin})


@pytest.mark.parametrize("origin", [
    "",
    "null",
    "http://10.0.0.5:8081",
    "http://10.0.0.5.example.org",
    "http://user@10.0.0.5",
    "https://other.example.com",
    "http://console.example.com",
    "https://console.example.com.example.org",
    "http://localhost:3000",
    "file://10.0.0.5",
    "http://[",
])
def test_other_origins_are_refused(client, origin):
    assert not _opens(client, {"origin": origin})


def test_console_behind_a_proxy_that_changes_the_host_connects(client):
    forwarded = {"x-forwarded-host": "redcell.example.net"}
    assert _opens(client, {"origin": "https://redcell.example.net", **forwarded})
    assert not _opens(client, {"origin": "https://blog.example.net", **forwarded})


def test_client_without_an_origin_connects(client):
    assert _opens(client, {})


def test_login_is_still_required_without_an_origin(client):
    client.cookies.clear()
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect(CHAT):
            pass
    assert refused.value.code == 4401
