"""The shells API serves terminal output from the database when the live buffer is gone."""

import asyncio

import pytest
from app.deps import ListParams
from app.routers.resources import close_shell, list_shells
from redcell_core import shell_output
from redcell_core.bus import bus, shell_channel
from redcell_core.db import session_scope
from redcell_core.models import Shell as ShellRow
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo


@pytest.fixture
async def redis_bus():
    await bus.connect()
    assert bus.transport == "redis"
    try:
        yield bus
    finally:
        await bus.close()


async def _shell(name: str) -> tuple[str, str]:
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        sh = await shells_repo.create(s, {"session_id": ses.id, "kind": "reverse", "label": "revsh",
                                          "status": "running", "remote_addr": "10.0.0.5:4001", "pty": True})
        return ses.id, sh.id


async def _listed_buffer(sid: str, shell_id: str) -> str:
    async with session_scope() as s:
        rows = await list_shells(sid, s, ListParams(), None, None)
    return next(r.buffer for r in rows if r.id == shell_id)


async def test_closed_shell_output_is_served_from_the_database(redis_bus):
    sid, shell_id = await _shell("api-closed")
    await redis_bus.publish(shell_channel(shell_id), "root@box:~# id\r\n")
    async with session_scope() as s:
        await shell_output.persist(redis_bus, s, shell_id)
        await shells_repo.set_status(s, shell_id, "closed")
    await redis_bus._redis.delete(f"shellbuf:{shell_id}")

    assert await _listed_buffer(sid, shell_id) == "root@box:~# id\r\n"


async def test_live_buffer_wins_over_the_stored_copy(redis_bus):
    sid, shell_id = await _shell("api-live")
    async with session_scope() as s:
        (await shells_repo.get(s, shell_id)).buffer = "older"
    await redis_bus.publish(shell_channel(shell_id), "newer")
    assert await _listed_buffer(sid, shell_id) == "newer"


async def test_closing_a_shell_removes_both_copies(redis_bus):
    _, shell_id = await _shell("api-clear")
    await redis_bus.publish(shell_channel(shell_id), "output")
    async with session_scope() as s:
        await shell_output.persist(redis_bus, s, shell_id)
    async with session_scope() as s:
        await close_shell(shell_id, s)

    assert await redis_bus.get_shell_buffer(shell_id) == ""
    async with session_scope() as s:
        assert await s.get(ShellRow, shell_id) is None
    assert shell_id not in await shell_output.flush_changed(redis_bus, limit=10_000)


async def test_listed_shell_has_the_position_where_its_live_output_ends(redis_bus):
    sid, shell_id = await _shell("Positions")
    stream = redis_bus.subscribe_shell(shell_id, ready := asyncio.Event())
    first = asyncio.create_task(anext(stream))
    await asyncio.wait_for(ready.wait(), timeout=5)
    await redis_bus.publish(shell_channel(shell_id), "caf\u00e9\r\n")
    text, end, stream_id = await asyncio.wait_for(first, timeout=5)
    await stream.aclose()
    assert text == "caf\u00e9\r\n"
    assert stream_id is not None
    async with session_scope() as s:
        row = next(r for r in await list_shells(sid, s, ListParams(), None, None) if r.id == shell_id)
    assert (row.buffer, row.buffer_end, row.buffer_stream) == (text, end, stream_id)
    await redis_bus.publish(shell_channel(shell_id), "id")
    assert await redis_bus.shell_snapshot(shell_id) == (text + "id", end + 2, stream_id)
