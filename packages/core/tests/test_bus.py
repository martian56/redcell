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
