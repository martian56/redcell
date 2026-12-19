"""Operator shell echo ordering (issue #458): a batched write ending in Enter shows the
command text before the command's output."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core.bus import shell_channel, shell_input_channel
from redcell_core.engine import opshell


class ScriptedBus:
    def __init__(self, chunks: list[str]) -> None:
        self.chunks = chunks
        self.published: list[tuple[str, str]] = []

    async def subscribe(self, channel: str):
        assert channel == shell_input_channel("sh-1")
        for c in self.chunks:
            yield c

    async def publish(self, channel: str, data: str) -> None:
        self.published.append((channel, data))


class EchoBackend:
    kind = "sim"
    vpn = None

    def __init__(self) -> None:
        self.ran: list[str] = []
        self.opened_for: list[str | None] = []

    async def run(self, cmd: str, on_output) -> None:
        self.ran.append(cmd)
        await on_output(f"OUT[{cmd}]\r\n")


@pytest.fixture
def backend(monkeypatch):
    b = EchoBackend()

    async def make(shell_id=None):
        b.opened_for.append(shell_id)
        return b

    @asynccontextmanager
    async def scope():
        yield None

    async def get(_s, _id):
        return SimpleNamespace(id="sh-1")

    monkeypatch.setattr(opshell, "_make_backend", make)
    monkeypatch.setattr(opshell, "session_scope", scope)
    monkeypatch.setattr(opshell.shells_repo, "get", get)
    return b


def _screen(bus: ScriptedBus) -> str:
    return "".join(d for ch, d in bus.published if ch == shell_channel("sh-1"))


@pytest.mark.asyncio
async def test_batched_command_echo_lands_before_its_output(backend):
    bus = ScriptedBus(["e", "cho abcdef\r"])
    await opshell.run_operator_shell(bus, "sh-1")
    screen = _screen(bus)
    assert backend.ran == ["echo abcdef"]
    assert screen.index("echo abcdef\r\n") < screen.index("OUT[echo abcdef]")
    assert screen.endswith(opshell._PROMPT)


@pytest.mark.asyncio
async def test_pasted_lines_each_echo_before_their_output(backend):
    bus = ScriptedBus(["id\rwhoami\r"])
    await opshell.run_operator_shell(bus, "sh-1")
    screen = _screen(bus)
    assert backend.ran == ["id", "whoami"]
    assert screen.index("id\r\n") < screen.index("OUT[id]") < screen.index("whoami\r\n") < screen.index("OUT[whoami]")


@pytest.mark.asyncio
async def test_backspace_echo_only_erases_typed_text(backend):
    bus = ScriptedBus(["\x7fab\x7fc\r"])
    await opshell.run_operator_shell(bus, "sh-1")
    screen = _screen(bus)
    assert backend.ran == ["ac"]
    assert "ab\b \bc\r\n" in screen
    assert screen.count("\b \b") == 1


@pytest.mark.asyncio
async def test_partial_line_is_echoed_without_running(backend):
    bus = ScriptedBus(["ls -la"])
    await opshell.run_operator_shell(bus, "sh-1")
    assert backend.ran == []
    assert _screen(bus).endswith("ls -la")


@pytest.mark.asyncio
async def test_backend_is_built_for_the_shell_being_opened(backend):
    bus = ScriptedBus([])
    await opshell.run_operator_shell(bus, "sh-1")
    assert backend.opened_for == ["sh-1"]
    assert "# sim terminal ready" in _screen(bus)


@pytest.mark.asyncio
async def test_vpn_backend_announces_the_session_vpn_container(backend):
    backend.vpn = "openvpn"
    bus = ScriptedBus(["id\r"])
    await opshell.run_operator_shell(bus, "sh-1")
    screen = _screen(bus)
    assert "# session VPN container terminal ready" in screen
    assert backend.ran == ["id"]
    assert screen.index("id\r\n") < screen.index("OUT[id]")


@pytest.mark.asyncio
async def test_make_backend_prefers_the_session_vpn_container(monkeypatch):
    vpn_backend = EchoBackend()
    vpn_backend.vpn = "wireguard"
    seen: list[str | None] = []

    @asynccontextmanager
    async def scope():
        yield None

    async def get_settings(_s):
        return SimpleNamespace(execution=None)

    async def vpn_session_backend(shell_id, _cfg):
        seen.append(shell_id)
        return vpn_backend if shell_id == "sh-vpn" else None

    monkeypatch.setattr(opshell, "session_scope", scope)
    monkeypatch.setattr(opshell.settings_repo, "get", get_settings)
    monkeypatch.setattr(opshell, "_vpn_session_backend", vpn_session_backend)

    assert await opshell._make_backend("sh-vpn") is vpn_backend
    fallback = await opshell._make_backend("sh-plain")
    assert fallback is not vpn_backend and fallback.kind == "sim"
    assert seen == ["sh-vpn", "sh-plain"]
