import asyncio

import pytest
from app.main import app
from app.routers import resources
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import runs as runs_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _new_run(sid, **values):
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "resume", "phase": "Exploitation",
                                         "model": "kimi-k3", **values})
        return run.id


@pytest.fixture
def resume(monkeypatch):
    queued = []

    async def enqueue(name, *args):
        queued.append((name, *args))

    monkeypatch.setattr(resources.queue, "enqueue", enqueue)
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Resume", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]

        def go(**values):
            rid = c.portal.call(lambda: _new_run(sid, **values))
            r = c.post(f"/api/v1/runs/{rid}/resume")
            status = c.get(f"/api/v1/runs/{rid}").json()["status"]
            return r, status, ("run_engagement", rid) in queued

        yield go
        c.delete(f"/api/v1/sessions/{sid}")


@pytest.mark.parametrize("status", ["stopped", "failed"])
@pytest.mark.parametrize("tokens", [100, 160])
def test_a_run_with_no_tokens_left_cannot_be_resumed(resume, status, tokens):
    r, after, queued = resume(status=status, budget_tokens=100, tokens=tokens)
    assert r.status_code == 409
    assert r.json()["detail"] == "This run has used its token budget. Start a new run to carry on."
    assert after == status
    assert not queued


@pytest.mark.parametrize("values", [
    {"status": "stopped", "budget_tokens": 100, "tokens": 99},
    {"status": "stopped", "tokens": 5000},
    {"status": "stopped", "budget_tokens": 0, "tokens": 5000},
    {"status": "stopped", "budget_tokens": 10000, "tokens": 5000,
     "failure_reason": "Stopped at the budget limit: the orchestrator reached its 80-step limit"},
    {"status": "paused", "budget_tokens": 100, "tokens": 160},
])
def test_other_runs_still_resume(resume, values):
    r, after, queued = resume(**values)
    assert r.status_code == 200
    assert after == "running"
    assert queued
