import asyncio
import json

import pytest
from redcell_core.bus import bus, events_channel
from redcell_core.config import settings
from redcell_core.db import SessionLocal, session_scope
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from worker import tasks
from worker.tasks import run_engagement


@pytest.mark.asyncio
async def test_run_engagement_sim_publishes(monkeypatch):
    # This test exercises the simulator path; pin the mode so a live root .env
    # (REDCELL_RUN_MODE=live) doesn't route it into the LLM-backed runner.
    monkeypatch.setattr(settings, "run_mode", "sim")
    await bus.connect()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "W", "client": "C", "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "queued",
                                         "phase": "Recon", "model": "kimi-k3"})
        rid = run.id

    got = []

    async def collect():
        async for m in bus.subscribe(events_channel(rid)):
            got.append(json.loads(m))
            return

    collector = asyncio.create_task(collect())
    await asyncio.sleep(0.1)
    task = asyncio.create_task(run_engagement({}, rid))
    await asyncio.wait_for(collector, timeout=10)
    async with session_scope() as s:
        await runs_repo.set_status(s, rid, "stopped")
    await asyncio.wait_for(task, timeout=10)
    assert got and got[0]["runId"] == rid


async def _run_with_status(status):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "J", "client": "C", "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": status,
                                         "phase": "Recon", "model": "kimi-k3"})
        return run.id


def _record_starts(monkeypatch):
    started = []

    async def run_one(self, run_id):
        started.append(run_id)

    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(tasks.Simulator, "run_one", run_one)
    return started


@pytest.mark.asyncio
@pytest.mark.parametrize("status,starts", [("queued", True), ("running", True), ("paused", False),
                                           ("stopped", False), ("failed", False), ("completed", False)])
async def test_a_job_only_starts_a_run_that_is_waiting_for_it(monkeypatch, status, starts):
    started = _record_starts(monkeypatch)
    rid = await _run_with_status(status)
    await run_engagement({}, rid)
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
    assert started == ([rid] if starts else [])
    assert run.status == ("running" if starts else status)


@pytest.mark.asyncio
@pytest.mark.parametrize("committed", [True, False])
async def test_a_job_waits_for_the_resume_that_queued_it(monkeypatch, committed):
    started = _record_starts(monkeypatch)
    rid = await _run_with_status("stopped")
    async with SessionLocal() as s:
        assert await runs_repo.change_status(s, rid, "running", allowed=("stopped",))
        job = asyncio.create_task(run_engagement({}, rid))
        await asyncio.sleep(0.3)
        assert not job.done() and started == []
        if committed:
            await s.commit()
        else:
            await s.rollback()
    await asyncio.wait_for(job, timeout=10)
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
    assert started == ([rid] if committed else [])
    assert run.status == ("running" if committed else "stopped")


@pytest.mark.asyncio
async def test_plan_turn_answers_a_planning_chat_and_never_runs_it(monkeypatch):
    from redcell_core.repositories import chat as chat_repo
    from worker.settings import WorkerSettings
    from worker.tasks import plan_turn

    monkeypatch.setattr(settings, "run_mode", "sim")
    await bus.connect()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "P", "client": "", "kind": "general", "status": "planning",
                                             "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "Planning", "kind": "planning",
                                         "status": "planning", "phase": "Planning", "model": "kimi-k3"})
        await chat_repo.create(s, run.id, "operator", "Test https://shop.acme.io")
        rid, sid = run.id, ses.id

    await plan_turn({}, rid)
    await run_engagement({}, rid)
    async with session_scope() as s:
        chat = await chat_repo.list_for_run(s, rid)
        ses = await sessions_repo.get(s, sid)
        run = await runs_repo.get(s, rid)
    assert any(m.card and m.card["type"] == "settings" for m in chat)
    assert ses.targets == ["https://shop.acme.io"] and run.status == "planning"
    assert plan_turn in WorkerSettings.functions
