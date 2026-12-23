import asyncio

import pytest
from app.main import app
from app.routers import resources
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import runs as runs_repo

STATUSES = ("planning", "queued", "running", "paused", "completed", "failed", "stopped")
ALLOWED = {
    "pause": ({"running"}, "paused"),
    "resume": ({"paused", "stopped", "failed"}, "running"),
    "stop": ({"queued", "running", "paused"}, "stopped"),
}


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _new_run(sid, status, kind="engagement"):
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "controls", "phase": "Exploitation",
                                         "model": "kimi-k3", "status": status, "kind": kind})
        return run.id


@pytest.fixture
def api(monkeypatch):
    queued, sent = [], []

    async def enqueue(name, *args):
        queued.append((name, *args))

    async def publish_json(channel, payload):
        sent.append((channel, payload))

    monkeypatch.setattr(resources.queue, "enqueue", enqueue)
    monkeypatch.setattr(resources.bus, "publish_json", publish_json)
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Controls", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        c.sid, c.queued, c.sent = sid, queued, sent
        yield c
        c.delete(f"/api/v1/sessions/{sid}")


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("action", ALLOWED)
def test_each_control_only_accepts_the_states_it_fits(api, action, status):
    allowed, result = ALLOWED[action]
    rid = api.portal.call(_new_run, api.sid, status)
    r = api.post(f"/api/v1/runs/{rid}/{action}")
    after = api.get(f"/api/v1/runs/{rid}").json()["status"]
    if status in allowed:
        assert r.status_code == 200
        assert r.json()["status"] == after == result
        assert [p["action"] for _, p in api.sent] == [action]
    else:
        assert r.status_code == 409
        assert r.json()["detail"].endswith(f"This run is {status}.")
        assert after == status
        assert api.sent == [] and api.queued == []


@pytest.mark.parametrize("other", ["queued", "running", "paused"])
@pytest.mark.parametrize("status", ["stopped", "failed"])
def test_an_old_run_cannot_resume_next_to_a_live_one(api, status, other):
    old = api.portal.call(_new_run, api.sid, status)
    live = api.portal.call(_new_run, api.sid, other)
    r = api.post(f"/api/v1/runs/{old}/resume")
    assert r.status_code == 409
    assert "already has a run in progress" in r.json()["detail"]
    assert api.get(f"/api/v1/runs/{old}").json()["status"] == status
    assert api.get(f"/api/v1/runs/{live}").json()["status"] == other
    assert api.queued == []


def test_a_planning_chat_never_resumes_as_a_run(api):
    rid = api.portal.call(_new_run, api.sid, "stopped", "planning")
    r = api.post(f"/api/v1/runs/{rid}/resume")
    assert r.status_code == 409
    assert "planning" in r.json()["detail"]
    assert api.queued == []


def test_a_pause_that_loses_to_the_worker_keeps_the_final_status(api, monkeypatch):
    rid = api.portal.call(_new_run, api.sid, "running")
    load = resources._get_run

    async def finishes_after_load(s, run_id):
        run = await load(s, run_id)
        async with session_scope() as other:
            await runs_repo.set_status(other, run_id, "completed")
        return run

    with monkeypatch.context() as m:
        m.setattr(resources, "_get_run", finishes_after_load)
        r = api.post(f"/api/v1/runs/{rid}/pause")
    assert r.status_code == 409
    assert api.get(f"/api/v1/runs/{rid}").json()["status"] == "completed"


def test_a_resume_that_races_a_stop_does_not_start_a_second_run(api, monkeypatch):
    rid = api.portal.call(_new_run, api.sid, "running")
    load = resources._get_run

    async def replaced_after_load(s, run_id):
        run = await load(s, run_id)
        async with session_scope() as other:
            await runs_repo.set_status(other, run_id, "stopped")
        await _new_run(api.sid, "queued")
        return run

    with monkeypatch.context() as m:
        m.setattr(resources, "_get_run", replaced_after_load)
        r = api.post(f"/api/v1/runs/{rid}/resume")
    assert r.status_code == 409
    assert api.get(f"/api/v1/runs/{rid}").json()["status"] == "stopped"
    assert api.queued == []


@pytest.mark.parametrize("status", ["paused", "stopped", "failed"])
def test_a_resume_is_only_visible_once_its_job_is_queued(api, monkeypatch, status):
    rid = api.portal.call(_new_run, api.sid, status)
    seen = []

    async def enqueue(name, *args):
        async with session_scope() as other:
            seen.append((await runs_repo.get(other, rid)).status)

    monkeypatch.setattr(resources.queue, "enqueue", enqueue)
    assert api.post(f"/api/v1/runs/{rid}/resume").status_code == 200
    assert seen == [status]
    assert api.get(f"/api/v1/runs/{rid}").json()["status"] == "running"


@pytest.mark.parametrize("broken", ["publish", "enqueue"])
@pytest.mark.parametrize("status", ["paused", "stopped", "failed"])
def test_a_resume_that_could_not_be_sent_can_be_tried_again(api, monkeypatch, status, broken):
    rid = api.portal.call(_new_run, api.sid, status)

    async def refuse(*args):
        raise ConnectionError("redis is away")

    with monkeypatch.context() as m:
        if broken == "publish":
            m.setattr(resources.bus, "publish_json", refuse)
        else:
            m.setattr(resources.queue, "enqueue", refuse)
        assert api.post(f"/api/v1/runs/{rid}/resume").status_code == 503
    assert api.get(f"/api/v1/runs/{rid}").json()["status"] == status
    assert api.post(f"/api/v1/runs/{rid}/resume").status_code == 200
    assert api.queued == [("run_engagement", rid)]
