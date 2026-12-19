"""A real TCP callback on a real local listener reaches the caught registry, the
executor note and list_shells (issue #433)."""

import asyncio
import socket

from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import caught
from redcell_core.engine.listeners import ListenerManager
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def _wait_for(predicate, timeout: float = 5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = await predicate()
        if value:
            return value
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met before timeout")
        await asyncio.sleep(0.02)


async def test_real_callback_is_caught_noted_and_listed():
    bus = Bus(settings.redis_url)
    await bus.connect()
    port = _free_port()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "live-catch", "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Exploitation", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
        ses.active_run_id = run.id
        listener = await listeners_repo.create(s, {"session_id": ses.id, "kind": "tcp",
                                                   "bind": f"127.0.0.1:{port}", "status": "starting",
                                                   "sessions_count": 0})
        sid, rid, lid = ses.id, run.id, listener.id
    caught.clear(sid)
    lm = ListenerManager(bus)
    writer = None
    try:
        assert await lm.start(lid) == "listening"
        assert lid in lm.live_listener_ids()

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        local = writer.get_extra_info("sockname")
        remote = f"{local[0]}:{local[1]}"

        async def caught_shell():
            async with session_scope() as s:
                rows = await shells_repo.list_for_session(s, sid, kind="reverse")
            return rows[0] if rows and lm.live_shell_ids() else None

        shell = await _wait_for(caught_shell)
        assert shell.status == "running"
        assert shell.remote_addr == remote
        assert lm.live_shell_ids() == {shell.id}
        assert caught.recent(sid) == [{"id": shell.id, "remote": remote}]

        r = LiveRunner(bus, rid)
        r.session_id = sid
        note = r._caught_shells_note()
        assert shell.id in note and remote in note
        assert r._caught_shells_note() == ""

        listed = await r._list_shells({})
        assert [sh["id"] for sh in listed["shells"]] == [shell.id]
        assert listed["shells"][0]["remote"] == remote

        writer.close()
        await writer.wait_closed()
        writer = None

        async def released():
            if lm.live_shell_ids():
                return False
            async with session_scope() as s:
                return (await shells_repo.get(s, shell.id)).status == "closed"

        await _wait_for(released)
        assert (await r._list_shells({}))["count"] == 0
    finally:
        if writer is not None:
            writer.close()
        await lm.stop_all()
        caught.clear(sid)
        await bus.close()
    assert lm.live_listener_ids() == set()
