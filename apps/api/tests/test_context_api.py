"""The context of a run over the API: how full it is, asking for a compaction and reading past ones."""

import asyncio
import json

import pytest
import redis.asyncio as redis
from app.main import app
from app.routers import resources
from fastapi.testclient import TestClient
from redcell_core import seed, steer
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.repositories import agents as agents_repo
from redcell_core.repositories import compactions as compactions_repo
from redcell_core.repositories import decisions as decisions_repo
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import runs as runs_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _fresh_redis():
    steer._r = redis.from_url(settings.redis_url, decode_responses=True)


async def _run(sid, status, tokens=120_000):
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "ctx", "phase": "Recon", "model": "kimi-k3",
                                         "provider": "moonshot", "status": status})
        agent = await agents_repo.add(s, {"run_id": run.id, "name": "orchestrator", "role": "root",
                                          "status": "running", "action": "", "calls": 0})
        if tokens:
            await agents_repo.book_usage(s, agent.id, input_tokens=tokens, output_tokens=10, cost_usd=0.5,
                                         context={"tokens": tokens, "window": 200_000, "model": "kimi-k3"})
            await compactions_repo.create(s, {
                "run_id": run.id, "session_id": sid, "agent_id": agent.id, "agent": "orchestrator",
                "trigger": "auto", "method": "summary", "tokens_before": 182_000, "tokens_after": 24_000,
                "window": 200_000, "messages_dropped": 40, "summary": "notes", "facts": "state"})
        return run.id


@pytest.fixture
def api(monkeypatch):
    queued = []

    async def enqueue(name, *args):
        queued.append((name, *args))

    monkeypatch.setattr(resources.queue, "enqueue", enqueue)
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        c.sid = c.post("/api/v1/sessions", json={"name": "Context", "client": "QA", "scope": ["*.t"],
                                                 "targets": ["https://t"]}).json()["id"]
        c.queued = queued
        yield c
        c.delete(f"/api/v1/sessions/{c.sid}")


def test_context_shows_use_and_the_next_compaction(api):
    rid = api.portal.call(_run, api.sid, "running")
    body = api.get(f"/api/v1/runs/{rid}/context").json()
    assert body["agent"]["contextTokens"] == 120_000 and body["agent"]["contextWindow"] == 200_000
    assert body["autoCompact"] is True and body["compactAtTokens"] == 160_000 and body["pending"] is False


def test_a_live_run_compacts_at_its_next_step(api):
    rid = api.portal.call(_run, api.sid, "running")
    r = api.post(f"/api/v1/runs/{rid}/compact", json={"focus": "the admin panel"})
    assert r.status_code == 202 and r.json() == {"status": "next_step"} and not api.queued
    assert api.get(f"/api/v1/runs/{rid}/context").json()["pending"] is True
    assert api.portal.call(steer.take_compact, rid) == {"focus": "the admin panel"}


def test_an_idle_run_is_compacted_by_the_worker(api):
    rid = api.portal.call(_run, api.sid, "completed")
    assert api.post(f"/api/v1/runs/{rid}/compact", json={}).json() == {"status": "started"}
    assert api.queued == [("compact_run", rid)]


def test_a_run_without_any_use_has_nothing_to_compact(api):
    rid = api.portal.call(_run, api.sid, "completed", 0)
    assert api.post(f"/api/v1/runs/{rid}/compact", json={}).status_code == 409
    assert api.get(f"/api/v1/runs/{rid}/context").json()["agent"]["contextTokens"] is None


def test_past_compactions_can_be_read(api):
    rid = api.portal.call(_run, api.sid, "completed")
    rows = api.get(f"/api/v1/runs/{rid}/compactions").json()
    assert [(r["tokensBefore"], r["tokensAfter"], r["summary"]) for r in rows] == [(182_000, 24_000, "notes")]


@pytest.mark.parametrize("percent", [10, 100])
def test_the_threshold_setting_is_bounded(api, percent):
    current = api.get("/api/v1/settings").json()
    execution = {**current["execution"], "compactAtPercent": percent}
    r = api.post("/api/v1/settings", json={**current, "execution": execution})
    assert r.status_code == 422


def test_a_run_that_ends_while_the_request_is_stored_is_handed_to_the_worker(api, monkeypatch):
    rid = api.portal.call(_run, api.sid, "running")
    store = steer.request_compact

    async def end_then_store(run_id, focus=None):
        async with session_scope() as s:
            await runs_repo.set_status(s, run_id, "completed")
        return await store(run_id, focus)

    monkeypatch.setattr(resources.steer, "request_compact", end_then_store)
    assert api.post(f"/api/v1/runs/{rid}/compact", json={}).json() == {"status": "started"}
    assert api.queued == [("compact_run", rid)]


async def _two_agents(sid):
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "twins", "phase": "Recon", "model": "kimi-k3",
                                         "provider": "moonshot", "status": "running"})
        ids = []
        for i in range(2):
            agent = await agents_repo.add(s, {"run_id": run.id, "name": "recon", "role": "executor", "status": "done"})
            step = await decisions_repo.open(s, run_id=run.id, session_id=sid, agent="recon", agent_id=agent.id,
                                             tool=f"tool{i}", args="{}")
            await events_repo.record(s, run.id, "recon", "steer", f"event {i}", agent_id=agent.id)
            await findings_repo.create(s, {"session_id": sid, "run_id": run.id, "title": f"Finding {i}",
                                           "severity": "low", "location": f"/{i}", "decision_id": step.id})
            ids.append(agent.id)
        return run.id, ids


def test_steps_events_and_findings_can_be_read_for_one_agent(api):
    rid, ids = api.portal.call(_two_agents, api.sid)
    for i, aid in enumerate(ids):
        query = {"agentId": aid}
        assert [d["tool"] for d in api.get(f"/api/v1/runs/{rid}/decisions", params=query).json()] == [f"tool{i}"]
        events = api.get(f"/api/v1/runs/{rid}/events", params=query).json()
        assert [(e["text"], e["agentId"]) for e in events] == [(f"event {i}", aid)]
        assert [f["title"] for f in api.get(f"/api/v1/sessions/{api.sid}/findings", params=query).json()] == [f"Finding {i}"]
    assert api.get(f"/api/v1/runs/{rid}/decisions", params={"agentId": "ag-none"}).json() == []


async def _compaction_events(rid):
    async with session_scope() as s:
        return [(e.source, json.loads(e.text)) for e in await events_repo.list_for_run(s, rid, type="compaction")]


def test_a_request_is_recorded_so_the_chat_can_show_it(api):
    rid = api.portal.call(_run, api.sid, "running")
    api.post(f"/api/v1/runs/{rid}/compact", json={"focus": "the admin panel"})
    assert api.portal.call(_compaction_events, rid) == [
        ("operator", {"state": "requested", "agent": "orchestrator", "focus": "the admin panel"})]


async def _old_steps(sid):
    async with session_scope() as s:
        rids = []
        for _ in range(2):
            run = await runs_repo.create(s, {"session_id": sid, "name": "old", "phase": "Recon", "model": "kimi-k3",
                                             "provider": "moonshot", "status": "completed"})
            await decisions_repo.open(s, run_id=run.id, session_id=sid, agent="orchestrator", tool="nmap_scan", args="{}")
            await events_repo.record(s, run.id, "orchestrator", "steer", "an old event")
            rids.append(run.id)
        roots = [await agents_repo.add(s, {"run_id": rid, "name": "orchestrator", "role": "root", "status": "done"})
                 for rid in rids]
        return rids, [a.id for a in roots]


@pytest.mark.parametrize("what", ["decisions", "events"])
def test_an_agent_of_another_run_owns_nothing_in_this_one(api, what):
    (rid, _), (own, other) = api.portal.call(_old_steps, api.sid)
    assert len(api.get(f"/api/v1/runs/{rid}/{what}", params={"agentId": own}).json()) == 1
    assert api.get(f"/api/v1/runs/{rid}/{what}", params={"agentId": other}).json() == []
