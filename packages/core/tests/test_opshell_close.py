import asyncio
import sys

import pytest
from redcell_core.bus import Bus, shell_input_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import opshell
from redcell_core.engine.execution import RemoteDockerBackend
from redcell_core.repositories import proxies as proxies_repo
from redcell_core.repositories import servers as servers_repo
from redcell_core.repositories import session_servers as session_servers_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo


class SlowBackend:
    kind = "remote-docker"
    vpn = None

    def __init__(self) -> None:
        self.running = asyncio.Event()
        self.stopped = False
        self.closed = False
        self.ensured = False

    async def ensure(self, on_status=None) -> None:
        self.ensured = True

    async def run(self, cmd, on_output=None):
        self.running.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.stopped = True
            raise

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
async def terminal(monkeypatch):
    monkeypatch.setattr(opshell, "_CLOSE_POLL_SECONDS", 0.02)
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    async with session_scope() as s:
        sid = (await sessions_repo.create(s, {"name": "terminal", "client": "QA", "status": "active"})).id
        shell_id = (await shells_repo.create(s, {"session_id": sid, "kind": "interactive", "label": "op",
                                                 "status": "running", "pty": True})).id
    yield bus, sid, shell_id
    async with session_scope() as s:
        await shells_repo.delete(s, shell_id)
        await sessions_repo.delete(s, sid)
    await bus.close()


async def _screen_with(bus, shell_id, text):
    async with asyncio.timeout(10):
        while text not in await bus.get_shell_buffer(shell_id):
            await asyncio.sleep(0.01)


def _use(monkeypatch, backend):
    async def make(shell_id, on_status=None):
        return backend

    monkeypatch.setattr(opshell, "_make_backend", make)


@pytest.mark.parametrize("removed", ["shell", "session"])
async def test_closing_an_idle_terminal_ends_its_job(terminal, monkeypatch, removed):
    bus, sid, shell_id = terminal
    backend = SlowBackend()
    _use(monkeypatch, backend)
    job = asyncio.create_task(opshell.run_operator_shell(bus, shell_id))
    await _screen_with(bus, shell_id, "terminal ready")
    async with session_scope() as s:
        await (shells_repo.delete(s, shell_id) if removed == "shell" else sessions_repo.delete(s, sid))
    await asyncio.wait_for(job, timeout=10)
    assert backend.closed


async def test_closing_a_terminal_stops_the_command_it_is_running(terminal, monkeypatch):
    bus, _, shell_id = terminal
    backend = SlowBackend()
    _use(monkeypatch, backend)
    job = asyncio.create_task(opshell.run_operator_shell(bus, shell_id))
    await _screen_with(bus, shell_id, "terminal ready")
    async with asyncio.timeout(10):
        while not backend.running.is_set():
            await bus.publish(shell_input_channel(shell_id), "sleep 9999\r")
            await asyncio.sleep(0.02)
    async with session_scope() as s:
        await shells_repo.delete(s, shell_id)
    await asyncio.wait_for(job, timeout=10)
    assert backend.stopped and backend.closed


async def test_a_docker_failure_is_shown_and_never_simulated(terminal, monkeypatch):
    bus, _, shell_id = terminal

    async def broken(self, on_status=None):
        raise RuntimeError("docker run failed (125)")

    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr("redcell_core.engine.execution.LocalDockerBackend.ensure", broken)
    await asyncio.wait_for(opshell.run_operator_shell(bus, shell_id), timeout=10)
    screen = await bus.get_shell_buffer(shell_id)
    assert "could not open this terminal: docker run failed (125)" in screen
    assert "ready" not in screen
    async with session_scope() as s:
        assert (await shells_repo.get(s, shell_id)).status == "closed"


async def test_a_terminal_uses_the_server_and_proxy_of_its_session(terminal, monkeypatch):
    _, sid, shell_id = terminal
    built = {}
    backend = SlowBackend()

    def build(cfg, **kw):
        built.update(kw)
        return backend

    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(opshell, "build_backend", build)
    async with session_scope() as s:
        server = await servers_repo.create(s, {"name": "vps", "host": "203.0.113.7", "username": "root"}, "pw")
        proxy = await proxies_repo.create(s, {"label": "exit", "url": "socks5://203.0.113.9:1080", "kind": "socks5"})
        await session_servers_repo.attach(s, sid, server.id, "execution")
        await sessions_repo.update(s, sid, {"proxy_id": proxy.id})
    try:
        assert await opshell._make_backend(shell_id) is backend
        assert backend.ensured
        assert (built["server"].host, built["server_secret"]) == ("203.0.113.7", "pw")
        assert built["proxy_url"] == "socks5://203.0.113.9:1080"
        async with session_scope() as s:
            await proxies_repo.delete(s, proxy.id)
        with pytest.raises(opshell.TerminalError, match="proxy"):
            await opshell._make_backend(shell_id)
    finally:
        async with session_scope() as s:
            await servers_repo.delete(s, server.id)
            await proxies_repo.delete(s, proxy.id)


async def test_terminals_opened_together_start_the_container_one_at_a_time(terminal, monkeypatch):
    _, _, shell_id = terminal
    starting = 0
    most = 0

    class Starting(SlowBackend):
        kind = "local-docker"

        async def ensure(self, on_status=None) -> None:
            nonlocal starting, most
            starting += 1
            most = max(most, starting)
            await asyncio.sleep(0.02)
            starting -= 1

    monkeypatch.setattr(opshell, "_starting", {})
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(opshell, "build_backend", lambda cfg, **kw: Starting())
    await asyncio.gather(*[opshell._make_backend(shell_id) for _ in range(3)])
    assert most == 1


async def test_a_failed_terminal_is_closed_even_when_the_reason_cannot_be_sent(terminal, monkeypatch):
    bus, _, shell_id = terminal

    async def fail(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(opshell, "_make_backend", fail)
    monkeypatch.setattr(bus, "publish", fail)
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(opshell._open_backend(bus, shell_id), timeout=10)
    async with session_scope() as s:
        assert (await shells_repo.get(s, shell_id)).status == "closed"


async def test_stopping_an_image_transfer_kills_it_instead_of_waiting(monkeypatch):
    sending = asyncio.Event()
    started = []

    class Remote:
        closed = False

        class stdin:
            @staticmethod
            def write(data):
                sending.set()

            @staticmethod
            async def drain():
                await asyncio.Event().wait()

        def close(self):
            self.closed = True

    remote = Remote()

    class Connection:
        async def create_process(self, cmd, encoding=None):
            return remote

    async def connection():
        return Connection()

    spawn = asyncio.create_subprocess_exec

    async def endless(*args, **kwargs):
        code = "import sys\nwhile True: sys.stdout.buffer.write(b'x' * 65536)"
        started.append(await spawn(sys.executable, "-c", code, **kwargs))
        return started[0]

    backend = RemoteDockerBackend("203.0.113.7", "root")
    monkeypatch.setattr(backend, "connection", connection)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", endless)
    transfer = asyncio.create_task(backend._transfer_image())
    await asyncio.wait_for(sending.wait(), timeout=10)
    await asyncio.sleep(0.5)
    transfer.cancel()
    _, pending = await asyncio.wait({transfer}, timeout=5)
    assert not pending and transfer.cancelled()
    assert started[0].returncode is not None and remote.closed


async def test_the_reason_is_shown_before_the_closed_status_ends_the_job(terminal, monkeypatch):
    bus, _, shell_id = terminal
    publish = bus.publish

    async def fail(*args, **kwargs):
        raise RuntimeError("no such server")

    async def slow_publish(channel, data):
        await asyncio.sleep(0.3)
        await publish(channel, data)

    monkeypatch.setattr(opshell, "_make_backend", fail)
    monkeypatch.setattr(bus, "publish", slow_publish)
    await asyncio.wait_for(opshell.run_operator_shell(bus, shell_id), timeout=10)
    assert "could not open this terminal: no such server" in await bus.get_shell_buffer(shell_id)
    async with session_scope() as s:
        assert (await shells_repo.get(s, shell_id)).status == "closed"
