import asyncio

import pytest
from app.main import app
from app.routers import resources
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import findings as findings_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _finding(sid, title, status):
    async with session_scope() as s:
        row = await findings_repo.create(s, {"session_id": sid, "title": title, "severity": "info",
                                             "location": f"/{title}", "status": status})
        return row.id


@pytest.fixture
def api(monkeypatch):
    queued = []

    async def enqueue(name, *args):
        queued.append((name, *args))

    monkeypatch.setattr(resources.queue, "enqueue", enqueue)
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Retest", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        c.sid, c.queued = sid, queued
        yield c
        c.delete(f"/api/v1/sessions/{sid}")


def test_retest_all_queues_one_job_without_dismissed_findings(api):
    kept = [api.portal.call(_finding, api.sid, t, "candidate") for t in ("one", "two")]
    api.portal.call(_finding, api.sid, "three", "dismissed")
    assert api.post(f"/api/v1/sessions/{api.sid}/findings/retest-all").json() == {"queued": 2}
    (name, sid, ids), = api.queued
    assert (name, sid, sorted(ids)) == ("retest_findings", api.sid, sorted(kept))


def test_retest_all_queues_nothing_without_findings(api):
    api.portal.call(_finding, api.sid, "one", "dismissed")
    assert api.post(f"/api/v1/sessions/{api.sid}/findings/retest-all").json() == {"queued": 0}
    assert api.queued == []
