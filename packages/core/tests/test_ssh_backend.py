import asyncio

import asyncssh
import pytest
from redcell_core.engine import execution, ssh
from redcell_core.engine.execution import RemoteDockerBackend, SSHBackend


class _Sshd:
    """A real SSH server that runs each command with the local shell."""

    def __init__(self, key):
        self.key = key
        self.port = 0
        self.server = None
        self.conns = []
        self.hang = False
        self.commands = []

    async def start(self):
        sshd = self

        class Auth(asyncssh.SSHServer):
            def connection_made(self, conn):
                sshd.conns.append(conn)

            def begin_auth(self, username):
                return False

        async def handle(process):
            sshd.commands.append(process.command)
            if sshd.hang:
                process.stdout.write(b"partial\n")
                await asyncio.Event().wait()
            proc = await asyncio.create_subprocess_shell(
                process.command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            out, _ = await proc.communicate()
            process.stdout.write(out)
            process.exit(proc.returncode)

        self.server = await asyncssh.listen(
            "127.0.0.1", self.port, server_factory=Auth, server_host_keys=[self.key],
            process_factory=handle, encoding=None)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        for conn in self.conns:
            conn.abort()
        self.conns.clear()
        await self.server.wait_closed()


@pytest.fixture
async def sshd(tmp_path, monkeypatch):
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(tmp_path / "known_hosts"))
    server = _Sshd(asyncssh.generate_private_key("ssh-ed25519"))
    await server.start()
    real = ssh.connect

    async def connect(host, **kwargs):
        return await real(host, port=server.port, **kwargs)

    monkeypatch.setattr(ssh, "connect", connect)
    yield server
    await server.stop()


async def _until_closed(backend):
    for _ in range(100):
        if backend._conn.is_closed():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the client never noticed the dropped connection")


async def test_ssh_backend_reconnects_after_the_connection_dropped(sshd):
    backend = SSHBackend("127.0.0.1", "root")
    assert (await backend.run("echo one")).output == "one\n"
    await sshd.stop()
    await _until_closed(backend)
    await sshd.start()
    result = await backend.run("echo two")
    assert (result.exit_code, result.output) == (0, "two\n")
    await backend.close()


async def test_remote_docker_backend_reconnects_after_the_connection_dropped(sshd):
    backend = RemoteDockerBackend("127.0.0.1", "root")
    assert await backend._sh("echo one") == (0, "one\n")
    await sshd.stop()
    await _until_closed(backend)
    await sshd.start()
    assert await backend._sh("echo two") == (0, "two\n")
    await backend.close()


async def test_connecting_is_retried_while_the_server_is_down(sshd, monkeypatch):
    monkeypatch.setattr(ssh, "RETRY_DELAY", 0.2, raising=False)
    await sshd.stop()
    backend = SSHBackend("127.0.0.1", "root")
    pending = asyncio.create_task(backend.run("echo late"))
    await asyncio.sleep(0.1)
    await sshd.start()
    assert (await pending).output == "late\n"
    await backend.close()


async def test_output_that_is_not_utf8_is_kept_with_replacement_characters(sshd):
    backend = SSHBackend("127.0.0.1", "root")
    result = await backend.run("printf 'ok \\377 end\\n'")
    assert (result.exit_code, result.output) == (0, "ok \ufffd end\n")
    remote = RemoteDockerBackend("127.0.0.1", "root")
    assert await remote._sh("printf 'ok \\377 end\\n'") == (0, "ok \ufffd end\n")
    await backend.close()
    await remote.close()


@pytest.mark.parametrize("backend_cls", [SSHBackend, RemoteDockerBackend])
async def test_overlapping_calls_share_one_new_connection(sshd, backend_cls):
    backend = backend_cls("127.0.0.1", "root")
    await backend.connection()
    await sshd.stop()
    await _until_closed(backend)
    await sshd.start()
    conns = await asyncio.gather(*(backend.connection() for _ in range(5)))
    assert len({id(conn) for conn in conns}) == 1
    assert len(sshd.conns) == 1
    await backend.close()


async def test_a_changed_host_key_is_refused_when_reconnecting(sshd):
    backend = SSHBackend("127.0.0.1", "root")
    await backend.connection()
    await sshd.stop()
    await _until_closed(backend)
    sshd.key = asyncssh.generate_private_key("ssh-ed25519")
    await sshd.start()
    with pytest.raises(asyncssh.HostKeyNotVerifiable):
        await backend.connection()
    assert len(sshd.conns) == 1
    await backend.close()


async def test_remote_run_survives_a_drop_during_the_setsid_check(sshd, monkeypatch):
    backend = RemoteDockerBackend("127.0.0.1", "root")
    first = await backend.connection()

    async def check(cmd):
        first.abort()
        await first.wait_closed()
        return 0, ""

    monkeypatch.setattr(backend, "_sh", check)
    await backend.run("true")
    assert backend._conn is not first
    await backend.close()


async def test_killing_a_job_gives_up_when_the_server_does_not_answer(monkeypatch):
    backend = RemoteDockerBackend("127.0.0.1", "root")

    async def never(cmd):
        await asyncio.Event().wait()

    monkeypatch.setattr(backend, "_sh", never)
    monkeypatch.setattr(execution, "KILL_TIMEOUT", 0.05, raising=False)
    await asyncio.wait_for(backend._kill_job("abc"), 2)


async def test_a_connection_attempt_that_hangs_is_given_up(monkeypatch):
    calls = []

    async def hang(host, **kwargs):
        calls.append(host)
        await asyncio.Event().wait()

    monkeypatch.setattr(ssh, "connect", hang)
    monkeypatch.setattr(ssh, "CONNECT_TIMEOUT", 0.05, raising=False)
    monkeypatch.setattr(ssh, "RETRY_DELAY", 0.01)
    with pytest.raises(TimeoutError, match="no SSH connection to 203.0.113.9"):
        await asyncio.wait_for(ssh.reconnect(None, "203.0.113.9"), 2)
    assert len(calls) == 3


@pytest.mark.parametrize("how", ["abort", "close"])
@pytest.mark.parametrize("backend_cls, method, args", [
    (SSHBackend, "run", ("id",)),
    (SSHBackend, "read_file", ("/x",)),
    (SSHBackend, "file_exists", ("/x",)),
    (SSHBackend, "stage_file", ("/x", b"data")),
    (RemoteDockerBackend, "run", ("id",)),
    (RemoteDockerBackend, "_sh", ("id",)),
    (RemoteDockerBackend, "read_file", ("/x",)),
    (RemoteDockerBackend, "file_exists", ("/x",)),
    (RemoteDockerBackend, "stage_file", ("/x", b"data")),
    (RemoteDockerBackend, "write_secret", ("/x", b"data")),
])
async def test_a_drop_during_a_command_is_an_error_and_it_runs_once(sshd, backend_cls, method, args, how):
    sshd.hang = True
    backend = backend_cls("127.0.0.1", "root")
    backend._setsid = True
    pending = asyncio.create_task(getattr(backend, method)(*args))
    while not sshd.commands:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    getattr(sshd.conns[-1], how)()
    with pytest.raises((ConnectionError, asyncssh.ConnectionLost)):
        await asyncio.wait_for(pending, 5)
    assert len(sshd.commands) == 1
    await backend.close()
