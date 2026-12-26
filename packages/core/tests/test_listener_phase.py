"""A run enters Post-Exploitation when a shell is caught, not when a listener opens."""

import asyncio

import pytest
from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import live
from redcell_core.engine.listeners import ListenerManager
from redcell_core.engine.runner import LiveRunner
from redcell_core.models import Event, Listener, Run, Session, Shell
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from sqlalchemy import delete


@pytest.fixture
async def runner(monkeypatch):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Lst", "client": "C", "scope": ["10.0.0.5"], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "vendor/text-model"})
        await sessions_repo.set_active_run(s, ses.id, run.id)
        sid, rid = ses.id, run.id
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    manager = ListenerManager(bus)
    monkeypatch.setattr(live, "_listeners", manager)
    r = LiveRunner(bus, rid)
    r.session_id = sid
    yield r
    await manager.stop_all()
    async with session_scope() as s:
        await s.execute(delete(Event).where(Event.run_id == rid))
        for model in (Shell, Listener, Run):
            await s.execute(delete(model).where(model.session_id == sid))
        await s.execute(delete(Session).where(Session.id == sid))


async def _phase(r):
    async with session_scope() as s:
        return (await runs_repo.get(s, r.run_id)).phase


async def _listen(r):
    for port in range(settings.callback_port_min, settings.callback_port_max + 1):
        out = await r._start_listener(port, method="direct")
        if out["status"] == "listening":
            return port
    pytest.skip("no free callback port")


async def _catch(port):
    _, writer = await asyncio.open_connection("127.0.0.1", port)
    return writer


async def test_opening_a_listener_keeps_the_phase(runner):
    await _listen(runner)
    assert await _phase(runner) == "Reconnaissance"


async def test_a_listener_that_fails_to_start_keeps_the_phase(runner, monkeypatch):
    async def fail(listener_id):
        return "error"

    monkeypatch.setattr(live.get_listener_manager(), "start", fail)
    out = await runner._start_listener(settings.callback_port_min, method="direct")
    assert out["status"] == "error" and await _phase(runner) == "Reconnaissance"


async def test_a_caught_shell_moves_the_phase_once(runner):
    port = await _listen(runner)
    writers = [await _catch(port), await _catch(port)]
    events = []
    for _ in range(100):
        async with session_scope() as s:
            events = [e.text for e in await events_repo.list_for_run(s, runner.run_id)]
        if sum("caught reverse shell" in t for t in events) == 2 and "phase: Post-Exploitation" in events:
            break
        await asyncio.sleep(0.05)
    assert await _phase(runner) == "Post-Exploitation"
    assert events.count("phase: Post-Exploitation") == 1
    for w in writers:
        w.close()
    await asyncio.sleep(0.3)


async def test_a_shell_caught_after_the_run_ended_leaves_it_alone(runner):
    async with session_scope() as s:
        await runs_repo.set_status(s, runner.run_id, "stopped")
    await live.get_listener_manager()._announce(runner.session_id, "caught reverse shell sh-1 from 10.0.0.5:1")
    assert await _phase(runner) == "Reconnaissance"
