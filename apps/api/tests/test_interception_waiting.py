"""Pending interception approvals mark a run as waiting, support run-wide tool approval, and clear on stop."""

import asyncio

import pytest
import redis.asyncio as redis
from fastapi.testclient import TestClient
from redcell_core import seed, steer
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.models.run import Run
from redcell_core.repositories import interceptions as interceptions_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError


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
            events = {e["id"]: e for e in c.get(f"/api/v1/sessions/{sid}/interception-events").json()}
            assert events[ev1]["status"] == "approved"
            assert events[ev2]["status"] == "approved"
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


async def _decide(event_id: str, status: str) -> None:
    async with session_scope() as s:
        await interceptions_repo.decide_event(s, event_id, status, "system")


@pytest.mark.parametrize("body", [
    {"status": "approved", "approveToolForRun": True},
    {"status": "approved"},
])
def test_a_late_approval_does_not_change_an_already_denied_call(body):
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Supervised C")
        rid = c.portal.call(_new_run, sid)
        denied = c.portal.call(_pending_event, sid, rid, "shell_exec", {"command": "id"})
        waiting = c.portal.call(_pending_event, sid, rid, "shell_exec", {"command": "whoami"})
        c.portal.call(_decide, denied, "denied")

        late = c.post(f"/api/v1/sessions/{sid}/interception-events/{denied}/decide", json=body)
        assert late.status_code == 409
        assert c.portal.call(steer.is_tool_approved_for_run, rid, "shell_exec") is False
        events = {e["id"]: e for e in c.get(f"/api/v1/sessions/{sid}/interception-events").json()}
        assert events[denied]["status"] == "denied"
        assert events[denied]["decidedBy"] == "system"
        assert events[waiting]["status"] == "pending"


def test_a_stopped_run_cannot_get_a_run_wide_approval():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Supervised D")
        rid = c.portal.call(_new_run, sid)
        assert c.post(f"/api/v1/runs/{rid}/stop").status_code == 200
        ev = c.portal.call(_pending_event, sid, rid, "shell_exec", {"command": "id"})

        late = c.post(f"/api/v1/sessions/{sid}/interception-events/{ev}/decide",
                      json={"status": "approved", "approveToolForRun": True})
        assert late.status_code == 409
        assert c.portal.call(steer.is_tool_approved_for_run, rid, "shell_exec") is False


def test_run_wide_approval_is_stored_under_the_run_lock_and_before_the_sweep(monkeypatch):
    asyncio.run(_boot())
    seen = {}
    store = steer.approve_tool_for_run

    async def store_and_look(run_id: str, tool_name: str) -> None:
        await store(run_id, tool_name)
        try:
            async with session_scope() as s:
                await s.scalar(select(Run).where(Run.id == run_id).with_for_update(nowait=True))
            seen["locked"] = False
        except DBAPIError:
            seen["locked"] = True
        seen["event"] = await _pending_event(seen["sid"], run_id, tool_name, {"command": "whoami"})

    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = seen["sid"] = _session(c, "Supervised E")
        rid = c.portal.call(_new_run, sid)
        ev = c.portal.call(_pending_event, sid, rid, "shell_exec", {"command": "id"})
        monkeypatch.setattr(steer, "approve_tool_for_run", store_and_look)
        try:
            ok = c.post(f"/api/v1/sessions/{sid}/interception-events/{ev}/decide",
                        json={"status": "approved", "approveToolForRun": True})
            assert ok.status_code == 200
            assert seen["locked"] is True
            events = {e["id"]: e for e in c.get(f"/api/v1/sessions/{sid}/interception-events").json()}
            assert events[seen["event"]]["status"] == "approved"
        finally:
            c.portal.call(steer.clear_approved_tools, rid)
