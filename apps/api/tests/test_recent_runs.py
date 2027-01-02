"""Recent runs across sessions: live runs first, then by last activity, limited."""

import asyncio

from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import Run
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import runs as runs_repo
from sqlalchemy import update


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _settle_leftover_runs() -> None:
    async with session_scope() as s:
        await s.execute(update(Run).where(Run.status.in_(runs_repo.LIVE_STATUSES)).values(status="stopped"))


async def _new_run(sid: str, name: str, status: str, started_at: str) -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": name, "status": status,
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": started_at})
        return run.id


async def _touch(rid: str, ts: str) -> None:
    async with session_scope() as s:
        ev = await events_repo.record(s, rid, "orchestrator", "info", "tick")
        ev.ts = ts


from app.main import app  # noqa: E402


def test_recent_runs_endpoint():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        a = c.post("/api/v1/sessions", json={"name": "Recent A", "client": "QA", "scope": ["*.t"],
                                             "targets": ["https://t"]}).json()["id"]
        b = c.post("/api/v1/sessions", json={"name": "Recent B", "client": "QA", "scope": ["*.t"],
                                             "targets": ["https://t"]}).json()["id"]
        c.portal.call(_settle_leftover_runs)
        old_done = c.portal.call(_new_run, a, "old done", "completed", "2099-01-01T00:00:00+00:00")
        new_done = c.portal.call(_new_run, b, "new done", "failed", "2099-01-02T00:00:00+00:00")
        live = c.portal.call(_new_run, a, "live", "paused", "2098-01-01T00:00:00+00:00")
        c.portal.call(_touch, old_done, "2099-01-03T00:00:00+00:00")

        body = c.get("/api/v1/runs/recent?limit=50").json()
        ids = [r["id"] for r in body]
        assert ids.index(live) < ids.index(old_done) < ids.index(new_done)
        live_statuses = {"queued", "running", "paused"}
        flags = [r["status"] in live_statuses for r in body]
        assert flags == sorted(flags, reverse=True)

        by_id = {r["id"]: r for r in body}
        assert by_id[old_done]["sessionName"] == "Recent A"
        assert by_id[new_done]["sessionName"] == "Recent B"
        assert by_id[old_done]["lastActivityAt"] == "2099-01-03T00:00:00+00:00"
        assert by_id[new_done]["lastActivityAt"] == "2099-01-02T00:00:00+00:00"
        assert by_id[live]["sessionId"] == a and by_id[live]["name"] == "live"

        assert len(c.get("/api/v1/runs/recent?limit=2").json()) == 2
        assert len(c.get("/api/v1/runs/recent").json()) <= 8
        assert c.get("/api/v1/runs/recent?limit=0").status_code == 422

        c.post("/api/v1/auth/logout")
        assert c.get("/api/v1/runs/recent").status_code == 401


async def _fail(rid: str, reason: str) -> None:
    async with session_scope() as s:
        await runs_repo.set_failed(s, rid, reason)


def test_failed_run_exposes_its_failure_reason():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Failing", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        rid = c.portal.call(_new_run, sid, "broken", "running", "2097-01-01T00:00:00+00:00")
        assert c.get(f"/api/v1/runs/{rid}").json()["failureReason"] is None
        c.portal.call(_fail, rid, "execution backend unavailable: docker is down")
        run = c.get(f"/api/v1/runs/{rid}").json()
        assert run["status"] == "failed"
        assert run["failureReason"] == "execution backend unavailable: docker is down"
        listed = {r["id"]: r for r in c.get(f"/api/v1/sessions/{sid}/runs").json()}
        assert listed[rid]["failureReason"] == "execution backend unavailable: docker is down"
