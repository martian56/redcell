"""/health reports a degraded status when the bus has fallen back to memory."""

import contextlib
from types import SimpleNamespace

import pytest
from app import main as app_main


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
