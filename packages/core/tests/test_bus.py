import asyncio
import logging

import pytest
from redcell_core import bus as bus_module
from redcell_core.bus import Bus, control_channel, shell_channel
from redcell_core.config import settings


@pytest.mark.asyncio
async def test_memory_pubsub_roundtrip():
    bus = Bus("redis://127.0.0.1:1")  # unreachable -> memory backend
    await bus.connect()
    assert bus.transport == "memory"
    got = []

    async def sub():
        async for m in bus.subscribe("t"):
            got.append(m)
            return

    task = asyncio.create_task(sub())
    await asyncio.sleep(0.05)
    await bus.publish("t", "hello")
    await asyncio.wait_for(task, timeout=2)
    assert got == ["hello"]


def test_control_channel():
    assert control_channel("run-1") == "control:run-1"


@pytest.fixture
def live_fast_retry(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 3)
    monkeypatch.setattr(settings, "redis_connect_delay", 0)


@pytest.mark.asyncio
async def test_live_fallback_is_logged_and_unhealthy(live_fast_retry, monkeypatch, caplog):
    monkeypatch.setattr(logging.getLogger("redcell"), "propagate", True)
    bus = Bus("redis://127.0.0.1:1")
    with caplog.at_level("WARNING", logger="redcell"):
        await bus.connect()
    assert bus.transport == "memory"
    assert bus.is_fallback
    assert not await bus.ping()
    assert any("in-memory" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_live_connect_retries_until_redis_answers(live_fast_retry, monkeypatch):
    calls = []

    class FakeRedis:
        async def ping(self):
            calls.append(1)
            if len(calls) < 3:
                raise ConnectionError("not yet")
            return True

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert len(calls) == 3
    assert bus.transport == "redis"
    assert not bus.is_fallback
    assert await bus.ping()


@pytest.mark.asyncio
async def test_invalid_redis_url_in_sim_mode_falls_back_without_raising(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    bus = Bus("foo://x")
    await bus.connect()
    assert bus.transport == "memory"
    assert not bus.is_fallback
    assert await bus.ping()


@pytest.mark.asyncio
async def test_sim_mode_memory_bus_is_healthy(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert bus.transport == "memory"
    assert not bus.is_fallback
    assert await bus.ping()


async def _next(stream):
    return await asyncio.wait_for(anext(stream), timeout=2)


@pytest.mark.asyncio
async def test_shell_chunks_carry_the_position_the_snapshot_ends_at():
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert await bus.shell_snapshot("sh-1") == ("", None)
    ready = asyncio.Event()
    stream = bus.subscribe_shell("sh-1", ready)
    first = asyncio.create_task(_next(stream))
    await asyncio.wait_for(ready.wait(), timeout=2)

    await bus.publish(shell_channel("sh-1"), "one\n")
    text, start = await first
    assert text == "one\n"
    assert await bus.shell_snapshot("sh-1") == ("one\n", start)

    await bus.publish(shell_channel("sh-1"), "one\n")
    await bus.publish(shell_channel("sh-1"), "\u00e9")
    assert await _next(stream) == ("one\n", start + 4)
    assert await _next(stream) == ("\u00e9", start + 6)
    assert await bus.shell_snapshot("sh-1") == ("one\none\n\u00e9", start + 6)
    await stream.aclose()


@pytest.mark.asyncio
async def test_plain_subscribers_get_shell_output_without_positions():
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    ready = asyncio.Event()
    stream = bus.subscribe(shell_channel("sh-1"), ready)
    first = asyncio.create_task(_next(stream))
    await asyncio.wait_for(ready.wait(), timeout=2)
    await bus.publish(shell_channel("sh-1"), "id\r\n")
    assert await first == "id\r\n"
    await stream.aclose()


@pytest.mark.asyncio
async def test_a_lost_position_counter_restarts_above_the_old_one(monkeypatch):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    monkeypatch.setattr(bus_module.time, "time", lambda: 1000)
    await bus.publish(shell_channel("sh-1"), "before")
    _, before = await bus.shell_snapshot("sh-1")
    await bus.clear_shell_buffer("sh-1")
    monkeypatch.setattr(bus_module.time, "time", lambda: 1001)
    await bus.publish(shell_channel("sh-1"), "after")
    _, after = await bus.shell_snapshot("sh-1")
    assert after - len("after") > before


@pytest.mark.parametrize("raw", ["plain", "", "\x00", "\x00x\x00text", "\x0012"])
def test_output_without_a_position_is_passed_through(raw):
    assert bus_module._unpack_chunk(raw) == (raw, None)


@pytest.mark.asyncio
async def test_redis_subscription_is_ready_only_once_redis_confirms_it():
    confirm = asyncio.Event()

    class FakePubSub:
        async def subscribe(self, channel):
            pass

        async def listen(self):
            await confirm.wait()
            yield {"type": "subscribe", "data": 1}
            yield {"type": "message", "data": "hello"}

        async def unsubscribe(self, channel):
            pass

        async def aclose(self):
            pass

    class FakeRedis:
        def pubsub(self):
            return FakePubSub()

    bus = Bus("redis://unused")
    bus._redis = FakeRedis()
    ready = asyncio.Event()
    stream = bus.subscribe("t", ready)
    first = asyncio.create_task(_next(stream))
    await asyncio.sleep(0.01)
    assert not ready.is_set()
    confirm.set()
    assert await first == "hello"
    assert ready.is_set()
    await stream.aclose()
