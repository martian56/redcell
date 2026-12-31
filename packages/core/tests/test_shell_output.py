"""Terminal output is kept in the database, not only in the Redis live buffer."""

import asyncio

import pytest
from redcell_core import shell_output
from redcell_core.bus import SHELL_BUFFER_MAX, Bus, _MemoryBackend, bus, shell_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import live as live_mod
from redcell_core.engine.listeners import ListenerManager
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


async def _shell(name: str, kind: str = "reverse", status: str = "running") -> str:
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        sh = await shells_repo.create(s, {"session_id": ses.id, "kind": kind, "label": name,
                                          "status": status, "remote_addr": "10.0.0.5:4001", "pty": True})
        return sh.id


async def _stored(shell_id: str) -> str:
    async with session_scope() as s:
        return (await shells_repo.get(s, shell_id)).buffer


async def test_persist_keeps_output_after_live_buffer_is_gone(redis_bus):
    shell_id = await _shell("persist")
    await redis_bus.publish(shell_channel(shell_id), "uid=0(root) gid=0(root)\r\n")
    async with session_scope() as s:
        await shell_output.persist(redis_bus, s, shell_id)
        await shells_repo.set_status(s, shell_id, "closed")
    await redis_bus._redis.delete(f"shellbuf:{shell_id}")

    assert await redis_bus.get_shell_buffer(shell_id) == ""
    assert await _stored(shell_id) == "uid=0(root) gid=0(root)\r\n"


async def test_persist_does_not_wipe_stored_copy_when_live_buffer_is_empty(redis_bus):
    shell_id = await _shell("persist-empty")
    async with session_scope() as s:
        (await shells_repo.get(s, shell_id)).buffer = "earlier output"
    async with session_scope() as s:
        await shell_output.persist(redis_bus, s, shell_id)
    assert await _stored(shell_id) == "earlier output"


async def test_reconcile_persists_output_of_shells_it_closes(redis_bus, monkeypatch):
    gone_id = await _shell("reconcile-gone")
    await redis_bus.publish(shell_channel(gone_id), "whoami\r\nroot\r\n")
    lm = ListenerManager(redis_bus)
    monkeypatch.setattr(live_mod, "get_listener_manager", lambda: lm)

    result = await live_mod.reconcile_live_connections()

    assert gone_id in result["shells"]
    async with session_scope() as s:
        row = await shells_repo.get(s, gone_id)
        assert row.status == "closed"
        assert row.buffer == "whoami\r\nroot\r\n"


async def test_flush_writes_only_shells_that_changed(redis_bus):
    changed_id = await _shell("flush-changed")
    quiet_id = await _shell("flush-quiet")
    await redis_bus.publish(shell_channel(changed_id), "a")
    await redis_bus.publish(shell_channel(quiet_id), "b")
    await shell_output.flush_pending(redis_bus)
    assert await _stored(changed_id) == "a"
    assert await _stored(quiet_id) == "b"

    async with session_scope() as s:
        (await shells_repo.get(s, quiet_id)).buffer = "untouched"
    await redis_bus.publish(shell_channel(changed_id), "c")

    taken = await shell_output.flush_changed(redis_bus)
    assert changed_id in taken
    assert quiet_id not in taken
    assert await _stored(changed_id) == "ac"
    assert await _stored(quiet_id) == "untouched"
    assert changed_id not in await shell_output.flush_changed(redis_bus)


async def test_flush_puts_marker_back_when_the_database_write_fails(redis_bus, monkeypatch):
    shell_id = await _shell("flush-fail")
    await redis_bus.publish(shell_channel(shell_id), "x")

    async def boom(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(shell_output, "_sync", boom)
    with pytest.raises(RuntimeError):
        await shell_output.flush_pending(redis_bus)
    monkeypatch.undo()

    await shell_output.flush_pending(redis_bus)
    assert await _stored(shell_id) == "x"


async def test_history_survives_a_lost_live_buffer_on_a_live_shell(redis_bus):
    shell_id = await _shell("lost-live")
    await redis_bus.publish(shell_channel(shell_id), "before the flush\r\n")
    await shell_output.flush_pending(redis_bus)
    await redis_bus._redis.delete(f"shellbuf:{shell_id}")

    await redis_bus.publish(shell_channel(shell_id), "after\r\n")
    await shell_output.flush_pending(redis_bus)

    assert await _stored(shell_id) == "before the flush\r\nafter\r\n"
    assert await redis_bus.get_shell_buffer(shell_id) == "before the flush\r\nafter\r\n"
    await redis_bus.publish(shell_channel(shell_id), "more\r\n")
    await shell_output.flush_pending(redis_bus)
    assert await _stored(shell_id) == "before the flush\r\nafter\r\nmore\r\n"


async def test_stored_copy_is_capped_and_drops_nul_bytes(redis_bus):
    shell_id = await _shell("cap")
    await redis_bus.publish(shell_channel(shell_id), "é" * SHELL_BUFFER_MAX)
    await redis_bus.publish(shell_channel(shell_id), "ta\x00il")
    async with session_scope() as s:
        await shell_output.persist(redis_bus, s, shell_id)
    stored = await _stored(shell_id)
    assert len(stored.encode("utf-8")) <= SHELL_BUFFER_MAX
    assert stored.endswith("tail")
    assert "\x00" not in stored


async def test_clear_removes_live_buffer_and_markers(redis_bus):
    shell_id = await _shell("clear")
    await redis_bus.publish(shell_channel(shell_id), "secret output")
    await redis_bus.clear_shell_buffer(shell_id)
    assert await redis_bus.get_shell_buffer(shell_id) == ""
    assert not await redis_bus._redis.sismember("shelldirty", shell_id)
    assert not await redis_bus._redis.sismember("shellfresh", shell_id)


async def test_memory_backend_tracks_changes_and_history():
    mem = Bus("redis://127.0.0.1:1")
    await mem.connect()
    assert mem.transport == "memory"
    await mem.publish(shell_channel("sh-m"), "new")
    assert await mem.take_dirty_shells(10) == ["sh-m"]
    assert await mem.take_dirty_shells(10) == []
    assert await mem.shell_buffer_with_history("sh-m", "old ") == "old new"
    assert await mem.shell_buffer_with_history("sh-m", "old ") == "old new"


@pytest.fixture
async def fallback_bus(redis_bus):
    mem = Bus(settings.redis_url)
    mem._memory = _MemoryBackend()
    mem._fallback = True
    return mem


async def _move(mem: Bus, redis_bus: Bus) -> None:
    await mem._move_shell_output(redis_bus._redis, mem._memory)


async def test_move_does_not_repeat_history_that_redis_still_has(redis_bus, fallback_bus):
    shell_id = await _shell("move-history")
    await redis_bus.publish(shell_channel(shell_id), "db-")
    await shell_output.flush_pending(redis_bus)

    await fallback_bus.publish(shell_channel(shell_id), "out")
    await shell_output.flush_pending(fallback_bus)
    assert await _stored(shell_id) == "db-out"
    await _move(fallback_bus, redis_bus)

    assert await redis_bus.get_shell_buffer(shell_id) == "db-out"


@pytest.mark.parametrize("flushed", [False, True])
async def test_move_restores_full_history_when_redis_lost_the_buffer(redis_bus, fallback_bus, flushed):
    shell_id = await _shell(f"move-lost-{flushed}")
    await redis_bus.publish(shell_channel(shell_id), "db-")
    await shell_output.flush_pending(redis_bus)
    await redis_bus._redis.delete(f"shellbuf:{shell_id}")

    await fallback_bus.publish(shell_channel(shell_id), "out")
    if flushed:
        await shell_output.flush_pending(fallback_bus)
    await _move(fallback_bus, redis_bus)
    await redis_bus.publish(shell_channel(shell_id), "-more")
    await shell_output.flush_pending(redis_bus)

    assert await redis_bus.get_shell_buffer(shell_id) == "db-out-more"
    assert await _stored(shell_id) == "db-out-more"


async def test_move_can_be_repeated_after_it_already_reached_redis(redis_bus, fallback_bus):
    shell_id = await _shell("move-twice")
    async with session_scope() as s:
        (await shells_repo.get(s, shell_id)).buffer = "db-"
    await fallback_bus.publish(shell_channel(shell_id), "é")
    await _move(fallback_bus, redis_bus)
    await _move(fallback_bus, redis_bus)
    assert await redis_bus.get_shell_buffer(shell_id) == "é"

    await shell_output.flush_pending(fallback_bus)
    await fallback_bus.publish(shell_channel(shell_id), "B")
    await _move(fallback_bus, redis_bus)
    await _move(fallback_bus, redis_bus)
    await shell_output.flush_pending(redis_bus)

    assert await redis_bus.get_shell_buffer(shell_id) == "db-éB"
    assert await _stored(shell_id) == "db-éB"


async def test_move_applies_a_clear_from_the_fallback_once(redis_bus, fallback_bus):
    shell_id = await _shell("move-clear")
    await redis_bus.publish(shell_channel(shell_id), "old-output")
    await fallback_bus.clear_shell_buffer(shell_id)
    await _move(fallback_bus, redis_bus)
    assert await redis_bus.get_shell_buffer(shell_id) == ""
    assert not await redis_bus._redis.sismember("shelldirty", shell_id)

    await redis_bus.publish(shell_channel(shell_id), "new")
    await _move(fallback_bus, redis_bus)
    assert await redis_bus.get_shell_buffer(shell_id) == "new"


async def test_move_carries_the_output_position_over_to_redis(redis_bus, fallback_bus):
    shell_id = await _shell("move-position")
    await redis_bus.publish(shell_channel(shell_id), "before-")
    _, before, redis_stream = await redis_bus.shell_snapshot(shell_id)
    await fallback_bus.publish(shell_channel(shell_id), "during")
    _, during, mem_stream = await fallback_bus.shell_snapshot(shell_id)
    assert mem_stream != redis_stream
    await _move(fallback_bus, redis_bus)
    text, moved, moved_stream = await redis_bus.shell_snapshot(shell_id)
    await _move(fallback_bus, redis_bus)
    assert await redis_bus.shell_snapshot(shell_id) == (text, moved, moved_stream)

    assert text == "before-during"
    assert moved_stream not in (None, redis_stream, mem_stream)
    assert moved == max(before + len("during"), during)
    await redis_bus.publish(shell_channel(shell_id), "-after")
    assert await redis_bus.shell_snapshot(shell_id) == ("before-during-after", moved + len("-after"), moved_stream)


async def test_move_replaces_the_stream_when_redis_lost_only_the_position(redis_bus, fallback_bus):
    shell_id = await _shell("move-lost-position")
    await redis_bus.publish(shell_channel(shell_id), "before-")
    await redis_bus._redis.delete(f"shellpos:{shell_id}")
    await fallback_bus.publish(shell_channel(shell_id), "during")
    _, during, mem_stream = await fallback_bus.shell_snapshot(shell_id)
    await _move(fallback_bus, redis_bus)
    assert await redis_bus.shell_snapshot(shell_id) == ("before-during", during, mem_stream)


async def test_move_keeps_the_changed_marker_of_newer_redis_output(redis_bus, fallback_bus):
    shell_id = await _shell("move-dirty")
    await fallback_bus.publish(shell_channel(shell_id), "A")
    await shell_output.flush_pending(fallback_bus)
    await redis_bus.publish(shell_channel(shell_id), "B")
    await _move(fallback_bus, redis_bus)
    assert await redis_bus._redis.sismember("shelldirty", shell_id)


def test_pick_buffer_prefers_live_buffer():
    assert shell_output.pick_buffer("live", "stored") == "live"
    assert shell_output.pick_buffer("", "stored") == "stored"
    assert shell_output.pick_buffer("", None) == ""


async def test_background_flush_saves_live_output(redis_bus):
    shell_id = await _shell("background")
    await redis_bus.publish(shell_channel(shell_id), "streaming")
    task = asyncio.create_task(shell_output.flush_forever(redis_bus, interval=0.05))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if await _stored(shell_id) == "streaming":
                break
    finally:
        task.cancel()
    assert await _stored(shell_id) == "streaming"


async def test_flush_drops_live_buffer_of_a_deleted_shell(redis_bus):
    shell_id = await _shell("orphan")
    async with session_scope() as s:
        await shells_repo.delete(s, shell_id)
    await redis_bus.publish(shell_channel(shell_id), "late output")
    await shell_output.flush_pending(redis_bus)
    assert await redis_bus.get_shell_buffer(shell_id) == ""
    assert not await redis_bus._redis.sismember("shellfresh", shell_id)


async def test_startup_catch_up_copies_buffers_written_before_tracking(redis_bus):
    shell_id = await _shell("catch-up")
    await redis_bus._redis.set(f"shellbuf:{shell_id}", "old history")
    await redis_bus._redis.srem("shelldirty", shell_id)

    assert await redis_bus.mark_buffered_shells_dirty(batch=2) >= 1
    await shell_output.flush_pending(redis_bus)
    assert await _stored(shell_id) == "old history"

    await redis_bus.mark_buffered_shells_dirty()
    await shell_output.flush_pending(redis_bus)
    assert await _stored(shell_id) == "old history"


async def test_memory_backend_catch_up_marks_buffered_shells():
    mem = Bus("redis://127.0.0.1:1")
    await mem.connect()
    await mem.publish(shell_channel("sh-c"), "x")
    await mem.take_dirty_shells(10)
    assert await mem.mark_buffered_shells_dirty() == 1
    assert await mem.take_dirty_shells(10) == ["sh-c"]


class _PausingBus:
    def __init__(self, inner, *, block_forever: bool = False) -> None:
        self._inner = inner
        self._block_forever = block_forever
        self.read_done = asyncio.Event()
        self.release = asyncio.Event()

    def __getattr__(self, name):
        return getattr(self._inner, name)

    async def shell_buffer_with_history(self, shell_id, stored):
        if self._block_forever:
            self.read_done.set()
            await asyncio.Event().wait()
        text = await self._inner.shell_buffer_with_history(shell_id, stored)
        self.read_done.set()
        await self.release.wait()
        return text


async def test_an_older_flush_read_cannot_overwrite_a_newer_close_save(redis_bus):
    shell_id = await _shell("race")
    await redis_bus.publish(shell_channel(shell_id), "old")
    slow = _PausingBus(redis_bus)
    flush = asyncio.create_task(shell_output.flush_changed(slow, limit=10_000))
    await asyncio.wait_for(slow.read_done.wait(), timeout=5)

    await redis_bus.publish(shell_channel(shell_id), " new")

    async def close_save():
        async with session_scope() as s:
            await shell_output.persist(redis_bus, s, shell_id)
            await shells_repo.set_status(s, shell_id, "closed")

    closing = asyncio.create_task(close_save())
    await asyncio.sleep(0.3)
    assert not closing.done()

    slow.release.set()
    await asyncio.wait_for(flush, timeout=5)
    await asyncio.wait_for(closing, timeout=5)
    assert await _stored(shell_id) == "old new"


async def test_a_cancelled_flush_puts_its_shells_back(redis_bus):
    shell_id = await _shell("cancelled")
    await redis_bus.publish(shell_channel(shell_id), "output")
    stuck = _PausingBus(redis_bus, block_forever=True)
    flush = asyncio.create_task(shell_output.flush_changed(stuck, limit=10_000))
    await asyncio.wait_for(stuck.read_done.wait(), timeout=5)
    flush.cancel()
    with pytest.raises(asyncio.CancelledError):
        await flush

    assert await redis_bus._redis.sismember("shelldirty", shell_id)
    await shell_output.flush_pending(redis_bus)
    assert await _stored(shell_id) == "output"
