"""/health reports a degraded status when the bus has fallen back to memory."""

import asyncio
import contextlib
from types import SimpleNamespace

import httpx
import pytest
from app import main as app_main
from redcell_core import bus as bus_module
from redcell_core.bus import Bus
from redcell_core.config import settings


class _FakeSession:
    async def execute(self, *_args, **_kwargs):
        return None


@contextlib.asynccontextmanager
async def _fake_session_scope():
    yield _FakeSession()


async def _storage_ok():
    return True


@pytest.mark.asyncio
async def test_health_is_degraded_when_redis_bus_is_in_fallback(monkeypatch):
    monkeypatch.setattr(app_main, "session_scope", _fake_session_scope)
    monkeypatch.setattr(app_main.storage, "ping", _storage_ok)

    async def _bus_fallback():
        return False

    monkeypatch.setattr(app_main, "bus", SimpleNamespace(ping=_bus_fallback))

    report = await app_main._health_report()

    assert report["status"] == "degraded"
    assert report["checks"]["db"] == "ok"
    assert report["checks"]["storage"] == "ok"
    assert report["checks"]["redis"] == "down"


@pytest.mark.asyncio
async def test_health_recovers_to_ok_when_redis_comes_back(monkeypatch):
    monkeypatch.setattr(app_main, "session_scope", _fake_session_scope)
    monkeypatch.setattr(app_main.storage, "ping", _storage_ok)
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    real_bus = Bus("redis://127.0.0.1:1")
    monkeypatch.setattr(app_main, "bus", real_bus)
    try:
        await real_bus.connect()
        degraded = await app_main._health_report()
        assert degraded["status"] == "degraded"
        assert degraded["checks"]["redis"] == "down"

        redis_up = True
        deadline = asyncio.get_running_loop().time() + 2.0
        while real_bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)

        healthy = await app_main._health_report()
        assert healthy["status"] == "ok"
        assert healthy["checks"]["redis"] == "ok"
    finally:
        await real_bus.close()


@pytest.mark.asyncio
async def test_api_health_route_reports_redis_fallback_and_recovery(monkeypatch):
    monkeypatch.setattr(app_main, "session_scope", _fake_session_scope)
    monkeypatch.setattr(app_main.storage, "ping", _storage_ok)
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    real_bus = Bus("redis://127.0.0.1:1")
    monkeypatch.setattr(app_main, "bus", real_bus)
    app = app_main.create_app()
    try:
        await real_bus.connect()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            degraded = (await client.get(f"{settings.api_prefix}/health")).json()
            assert degraded == {
                "status": "degraded",
                "checks": {"db": "ok", "redis": "down", "storage": "ok"},
            }

            redis_up = True
            deadline = asyncio.get_running_loop().time() + 2.0
            while real_bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.01)

            healthy = (await client.get(f"{settings.api_prefix}/health")).json()
            assert healthy == {
                "status": "ok",
                "checks": {"db": "ok", "redis": "ok", "storage": "ok"},
            }
    finally:
        await real_bus.close()
