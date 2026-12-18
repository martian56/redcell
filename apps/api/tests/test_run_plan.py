"""The orchestrator's task plan is readable over the API, on its own and in the run payload."""

import asyncio

from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import runs as runs_repo

PLAN = [
    {"id": "t1", "title": "map hosts", "status": "done", "note": "3 hosts"},
    {"id": "t2", "title": "test smb", "status": "in_progress", "note": ""},
]


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _new_run(sid: str) -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "plan", "status": "completed",
                                         "phase": "Reconnaissance", "model": "kimi-k3"})
        return run.id


async def _set_plan(rid: str) -> None:
    async with session_scope() as s:
        await runs_repo.set_plan(s, rid, PLAN)


from app.main import app  # noqa: E402


def test_run_plan_endpoint():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Plan", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        rid = c.portal.call(_new_run, sid)

        empty = c.get(f"/api/v1/runs/{rid}/plan")
        assert empty.status_code == 200 and empty.json() == []
        assert c.get(f"/api/v1/runs/{rid}").json()["plan"] == []

        c.portal.call(_set_plan, rid)
        assert c.get(f"/api/v1/runs/{rid}/plan").json() == PLAN
        assert c.get(f"/api/v1/runs/{rid}").json()["plan"] == PLAN
        listed = {r["id"]: r for r in c.get(f"/api/v1/sessions/{sid}/runs").json()}
        assert listed[rid]["plan"] == PLAN

        assert c.get("/api/v1/runs/run-nope/plan").status_code == 404
        c.post("/api/v1/auth/logout")
        assert c.get(f"/api/v1/runs/{rid}/plan").status_code == 401
