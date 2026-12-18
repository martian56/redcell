"""Reply tasks started by request handlers are tracked, drained on demand, and
settled by the app lifespan before the bus closes."""

import asyncio
import gc

from app import background, main
from app.routers import resources
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine


def test_spawn_holds_a_reference_until_done():
    async def body():
        gate = asyncio.Event()
        done = []

        async def work():
            await gate.wait()
            done.append(True)

        background.spawn(work())
        gc.collect()
        assert len(background.pending()) == 1
        gate.set()
        await background.drain()
        assert done == [True]
        assert background.pending() == set()

    asyncio.run(body())


def test_shutdown_cancels_tasks_past_the_grace_period():
    async def body():
        cancelled = []

        async def stuck():
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(True)
                raise

        background.spawn(stuck())
        await background.shutdown(grace=0.01)
        assert cancelled == [True]
        assert background.pending() == set()

    asyncio.run(body())


def test_lifespan_settles_reply_tasks_before_closing_the_bus(monkeypatch):
    order = []

    async def noop():
        return None

    async def fake_close():
        order.append("bus-closed")

    async def stuck_answer(rid, text, **kw):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            order.append("reply-cancelled")
            raise

    monkeypatch.setattr(main.bus, "connect", noop)
    monkeypatch.setattr(main.bus, "close", fake_close)
    monkeypatch.setattr(background, "SHUTDOWN_GRACE", 0.01)

    async def body():
        async with main.lifespan(main.app):
            background.spawn(stuck_answer("run-x", "hello"))

    asyncio.run(body())
    assert order == ["reply-cancelled", "bus-closed"]


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _pending_count():
    return len(background.pending())


def test_chat_send_reply_task_is_tracked_and_settled_on_shutdown(monkeypatch):
    events = []

    async def stuck_answer(rid, text, **kw):
        events.append("started")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            events.append("cancelled")
            raise

    monkeypatch.setattr(resources, "_answer_chat", stuck_answer)
    monkeypatch.setattr(background, "SHUTDOWN_GRACE", 0.01)
    asyncio.run(_boot())
    with TestClient(main.app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Bg", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        rid = c.post(f"/api/v1/sessions/{sid}/runs",
                     json={"name": "bg", "model": "kimi-k3"}).json()["id"]
        assert c.post(f"/api/v1/runs/{rid}/chat", json={"text": "hi"}).status_code == 200
        assert c.portal.call(_pending_count) == 1
    assert events == ["started", "cancelled"]
