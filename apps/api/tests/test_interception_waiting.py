"""Pending interception approvals mark a run as waiting, support run-wide tool approval, and clear on stop."""

import asyncio

import redis.asyncio as redis
from fastapi.testclient import TestClient
from redcell_core import seed, steer
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.repositories import interceptions as interceptions_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _fresh_redis():
    steer._r = redis.from_url(settings.redis_url, decode_responses=True)


async def _new_run(sid: str, status: str = "running") -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "supervised", "status": status,
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": "2099-01-01T00:00:00+00:00"})
        await sessions_repo.set_active_run(s, sid, run.id)
        return run.id


async def _pending_event(sid: str, rid: str, tool_name: str, args: dict) -> str:
    async with session_scope() as s:
        ev = await interceptions_repo.create_event(s, {
            "run_id": rid,
            "session_id": sid,
            "tool_name": tool_name,
            "arguments": args,
            "status": "pending",
        })
        return ev.id


from app.main import app  # noqa: E402


def _session(c: TestClient, name: str) -> str:
    return c.post("/api/v1/sessions", json={
        "name": name, "client": "QA", "scope": ["*.t"], "targets": ["https://t"],
        "interceptionMode": "supervised",
    }).json()["id"]


def test_pending_approval_marks_run_and_session_and_approve_all_clears_matching():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Supervised A")
        rid = c.portal.call(_new_run, sid)
        try:
            assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None

            ev1 = c.portal.call(_pending_event, sid, rid, "shell_exec", {"command": "id"})
            ev2 = c.portal.call(_pending_event, sid, rid, "shell_exec", {"command": "whoami"})

            wait = c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"]
            assert wait["kind"] == "approval"
            assert wait["eventId"] == ev1
            assert wait["toolName"] == "shell_exec"
            assert wait["pendingCount"] == 2

            ses = c.get(f"/api/v1/sessions/{sid}").json()
            assert ses["waitingRunId"] == rid
            assert ses["waitingForOperator"]["kind"] == "approval"
            assert ses["waitingForOperator"]["pendingCount"] == 2

            bad = c.post(f"/api/v1/sessions/{sid}/interception-events/{ev1}/decide",
                         json={"status": "denied", "approveToolForRun": True})
            assert bad.status_code == 422

            ok = c.post(f"/api/v1/sessions/{sid}/interception-events/{ev1}/decide",
                        json={"status": "approved", "approveToolForRun": True})
            assert ok.status_code == 200
            assert ok.json()["status"] == "approved"

            assert c.portal.call(steer.is_tool_approved_for_run, rid, "shell_exec") is True
            remaining = c.get(f"/api/v1/sessions/{sid}/interception-events?status=pending").json()
            assert all(e["id"] not in (ev1, ev2) for e in remaining)
            assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None
        finally:
            c.portal.call(steer.clear_approved_tools, rid)


def test_stopping_a_run_resolves_pending_approvals_and_clears_approved_tools():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Supervised B")
        rid = c.portal.call(_new_run, sid)
        ev = c.portal.call(_pending_event, sid, rid, "start_listener", {"port": 4444})
        c.portal.call(steer.approve_tool_for_run, rid, "shell_exec")
        assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"]["eventId"] == ev

        assert c.post(f"/api/v1/runs/{rid}/stop").status_code == 200
        assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None
        assert c.portal.call(steer.is_tool_approved_for_run, rid, "shell_exec") is False
        events = {e["id"]: e for e in c.get(f"/api/v1/sessions/{sid}/interception-events").json()}
        assert events[ev]["status"] == "denied"
        assert events[ev]["decidedBy"] == "system"
