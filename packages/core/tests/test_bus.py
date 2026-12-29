import asyncio
import logging

import pytest
from redcell_core import bus as bus_module
from redcell_core.bus import Bus, control_channel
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
    try:
        with caplog.at_level("WARNING", logger="redcell"):
            await bus.connect()
        assert bus.transport == "memory"
        assert bus.is_fallback
        assert not await bus.ping()
        assert any("in-memory" in r.getMessage() for r in caplog.records)
    finally:
        await bus.close()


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
    try:
        await bus.connect()
        assert len(calls) == 3
        assert bus.transport == "redis"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_reconnects_in_background_and_restores_health(monkeypatch, caplog):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 2)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)
    monkeypatch.setattr(logging.getLogger("redcell"), "propagate", True)

    attempts = 0
    published: list[tuple[str, str]] = []

    class FakeRedis:
        async def ping(self):
            nonlocal attempts
            attempts += 1
            if attempts < 4:
                raise ConnectionError("redis still booting")
            return True

        async def publish(self, channel: str, message: str):
            published.append((channel, message))

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        with caplog.at_level("INFO", logger="redcell"):
            await bus.connect()
            assert bus.transport == "memory"
            assert bus.is_fallback
            assert not await bus.ping()

            deadline = asyncio.get_running_loop().time() + 2.0
            while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.01)

        assert bus.transport == "redis"
        assert not bus.is_fallback
        assert await bus.ping()
        await bus.publish("control:run-1", "stop")
        assert published == [("control:run-1", "stop")]
        assert any("restored" in r.getMessage() for r in caplog.records)
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_subscriber_transitions_to_redis_on_recovery(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False
    redis_subscribed = asyncio.Event()
    redis_messages: asyncio.Queue[dict[str, str] | None] = asyncio.Queue()

    class FakePubSub:
        async def subscribe(self, channel: str):
            assert channel == "events:run-1"
            redis_subscribed.set()

        async def listen(self):
            while True:
                item = await redis_messages.get()
                if item is None:
                    return
                yield item

        async def unsubscribe(self, channel: str):
            pass

        async def aclose(self):
            pass

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pubsub(self):
            return FakePubSub()

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    got: list[str] = []
    ready = asyncio.Event()
    try:
        await bus.connect()
        assert bus.is_fallback

        async def reader():
            async for msg in bus.subscribe("events:run-1", ready=ready):
                got.append(msg)
                if len(got) == 2:
                    return

        task = asyncio.create_task(reader())
        await asyncio.wait_for(ready.wait(), timeout=2)
        await bus.publish("events:run-1", "from-memory")

        redis_up = True
        await asyncio.wait_for(redis_subscribed.wait(), timeout=2)
        await redis_messages.put({"type": "message", "data": "from-redis"})
        await asyncio.wait_for(task, timeout=2)
        assert got == ["from-memory", "from-redis"]
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_close_cancels_reconnect_and_wakes_subscribers(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    pings = 0
    closed = 0

    class FakeRedis:
        async def ping(self):
            nonlocal pings
            pings += 1
            raise ConnectionError("down")

        async def aclose(self):
            nonlocal closed
            closed += 1

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert bus.is_fallback

    ready = asyncio.Event()

    async def reader():
        async for _ in bus.subscribe("events:run-1", ready=ready):
            pass

    sub_task = asyncio.create_task(reader())
    await asyncio.wait_for(ready.wait(), timeout=2)
    await bus.close()
    await asyncio.wait_for(sub_task, timeout=2)

    pings_after_close = pings
    await asyncio.sleep(0.05)
    assert pings == pings_after_close
    assert closed == pings


@pytest.mark.asyncio
async def test_live_fallback_backoff_caps_and_closes_failed_clients(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 2.0)

    sleeps: list[float] = []
    closed = 0
    real_sleep = asyncio.sleep

    async def fake_sleep(delay: float):
        sleeps.append(delay)
        await real_sleep(0)

    class FakeRedis:
        async def ping(self):
            if len(sleeps) >= 6:
                return True
            raise ConnectionError("down")

        async def aclose(self):
            nonlocal closed
            closed += 1

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    monkeypatch.setattr(bus_module.asyncio, "sleep", fake_sleep)
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        deadline = asyncio.get_running_loop().time() + 2.0
        while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await real_sleep(0.005)
        assert bus.transport == "redis"
        assert sleeps == [2.0, 4.0, 8.0, 16.0, 30.0, 30.0]
        assert closed == 6
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_sim_mode_does_not_start_background_reconnect(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    pings = 0

    class FakeRedis:
        async def ping(self):
            nonlocal pings
            pings += 1
            raise ConnectionError("down")

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        await asyncio.sleep(0.05)
        assert pings == 1
        assert bus.transport == "memory"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_invalid_redis_url_in_sim_mode_falls_back_without_raising(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    bus = Bus("foo://x")
    try:
        await bus.connect()
        assert bus.transport == "memory"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_sim_mode_memory_bus_is_healthy(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        assert bus.transport == "memory"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()
