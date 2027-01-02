"""Device input from the WebSocket is validated and reaches the device as plain arguments."""

import asyncio
import contextlib
import json
import shlex
from types import SimpleNamespace

import pytest
from app.routers import ws as ws_router
from fastapi import WebSocketDisconnect

CONTAINER = "redcell-exec-ses-12345678"
PREFIX = ["docker", "exec", CONTAINER, "adb", "-s", "127.0.0.1:5555", "shell"]

AWKWARD_TEXT = [
    "hello",
    "two words",
    " ",
    "it's",
    "$(id)",
    "`id`",
    "$HOME",
    "a; id",
    "a && id",
    "a | id > /sdcard/x",
    "' ; id ; '",
    '" ; id ; "',
    "back\\slash",
    "\\$(id)",
    "-flag",
    "caf\u00e9",
]


class FakeConnection:
    def __init__(self) -> None:
        self.commands: list[str] = []

    async def run(self, command: str, **_kwargs):
        self.commands.append(command)
        return SimpleNamespace(stdout=b"")

    def close(self) -> None:
        pass


class FakeSocket:
    def __init__(self, messages: list[str]) -> None:
        self.messages = messages

    async def accept(self) -> None:
        pass

    async def close(self, code: int = 1000) -> None:
        raise AssertionError(f"closed with {code}")

    async def send_bytes(self, data: bytes) -> None:
        pass

    async def receive_text(self) -> str:
        await asyncio.sleep(0)
        if not self.messages:
            raise WebSocketDisconnect()
        return self.messages.pop(0)


@pytest.fixture
def device(monkeypatch):
    remote = FakeConnection()
    local: list[list[str]] = []
    state = SimpleNamespace(server=SimpleNamespace(host="10.0.0.5", username="root"))

    @contextlib.asynccontextmanager
    async def no_database():
        yield None

    async def get_session(_s, sid):
        return SimpleNamespace(id=sid)

    async def get_role(_s, _sid, _role):
        return SimpleNamespace(server_id="srv-1") if state.server else None

    async def get_server(_s, _sid):
        return state.server

    async def get_secret(_s, _sid):
        return None

    async def connect(_host, _user, _secret):
        return remote

    async def run_local(argv):
        local.append(argv)
        return b""

    async def capabilities():
        return {"features": {"dynamic_mobile": {"available": True}}}

    monkeypatch.setattr(ws_router, "_authed", lambda _ws: True)
    monkeypatch.setattr(ws_router, "session_scope", no_database)
    monkeypatch.setattr(ws_router.sessions_repo, "get", get_session)
    monkeypatch.setattr(ws_router.session_servers_repo, "get_by_role", get_role)
    monkeypatch.setattr(ws_router.servers_repo, "get", get_server)
    monkeypatch.setattr(ws_router.servers_repo, "get_secret", get_secret)
    monkeypatch.setattr(ws_router, "_ssh_connect", connect)
    monkeypatch.setattr(ws_router, "_local_run", run_local)
    monkeypatch.setattr("redcell_core.capabilities.host_capabilities", capabilities)

    async def play(*actions, attached: bool) -> list[list[str]]:
        if not attached:
            state.server = None
        sock = FakeSocket([json.dumps(a) for a in actions])
        await asyncio.wait_for(ws_router.ws_device(sock, "ses-12345678"), timeout=5)
        if attached:
            return [shlex.split(c) for c in remote.commands if "screencap" not in c]
        return [argv for argv in local if "screencap" not in " ".join(argv)]

    play.remote = remote
    return play


@pytest.mark.parametrize("attached", [True, False])
@pytest.mark.parametrize("text", AWKWARD_TEXT)
async def test_text_reaches_the_device_unchanged(device, text, attached):
    sent = await device({"type": "text", "text": text}, attached=attached)
    assert len(sent) == 1
    assert sent[0][:-1] == PREFIX
    assert shlex.split(sent[0][-1]) == ["input", "text", text]


@pytest.mark.parametrize("text", AWKWARD_TEXT)
async def test_remote_host_shell_sees_the_device_command_as_one_literal(device, text):
    await device({"type": "text", "text": text}, attached=True)
    command = next(c for c in device.remote.commands if "screencap" not in c)
    assert command == " ".join([*PREFIX, shlex.quote(f"input text {shlex.quote(text)}")])


@pytest.mark.parametrize("attached", [True, False])
async def test_taps_swipes_and_keys_still_work(device, attached):
    sent = await device(
        {"type": "tap", "x": 0, "y": 1279},
        {"type": "swipe", "x1": 1, "y1": 2, "x2": 3, "y2": 4},
        {"type": "key", "key": "KEYCODE_DEL"},
        {"type": "key", "key": "66"},
        attached=attached,
    )
    assert sent == [
        [*PREFIX, "input tap 0 1279"],
        [*PREFIX, "input swipe 1 2 3 4"],
        [*PREFIX, "input keyevent KEYCODE_DEL"],
        [*PREFIX, "input keyevent 66"],
    ]


@pytest.mark.parametrize("action", [
    None,
    [],
    "tap",
    {},
    {"type": ["tap"]},
    {"type": "shell", "text": "id"},
    {"type": "tap", "x": 1},
    {"type": "tap", "x": "1", "y": 2},
    {"type": "tap", "x": True, "y": 2},
    {"type": "tap", "x": 1.5, "y": 2},
    {"type": "tap", "x": -1, "y": 2},
    {"type": "tap", "x": 1, "y": 32768},
    {"type": "swipe", "x1": 1, "y1": 2, "x2": 3, "y2": "4; id"},
    {"type": "text"},
    {"type": "text", "text": ""},
    {"type": "text", "text": 5},
    {"type": "text", "text": "a\x00b"},
    {"type": "text", "text": "a\nid"},
    {"type": "text", "text": "a" * 1001},
    {"type": "key", "key": 66},
    {"type": "key", "key": ""},
    {"type": "key", "key": "KEYCODE_DEL\n"},
    {"type": "key", "key": "KEYCODE_DEL; id"},
    {"type": "key", "key": "$(id)"},
])
async def test_invalid_input_is_ignored_and_the_next_one_still_runs(device, action):
    sent = await device(action, {"type": "tap", "x": 1, "y": 2}, attached=True)
    assert sent == [[*PREFIX, "input tap 1 2"]]
