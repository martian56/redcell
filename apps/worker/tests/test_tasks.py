import asyncio
import json

import pytest
from redcell_core.bus import bus, events_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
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
