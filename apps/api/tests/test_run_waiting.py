"""The runs API reports a run blocked on an operator question, and stopping or answering clears it."""

import asyncio

import redis.asyncio as redis
from fastapi.testclient import TestClient
from redcell_core import seed, steer
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _fresh_redis():
    steer._r = redis.from_url(settings.redis_url, decode_responses=True)


async def _new_run(sid: str, status: str) -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "waiting", "status": status,
                                         "phase": "Exploitation", "model": "kimi-k3",
                                         "started_at": "2099-01-01T00:00:00+00:00"})
        return run.id


async def _ask(rid: str) -> str:
    async with session_scope() as s:
        msg = await chat_repo.create(s, rid, "assistant", "Raise to full?", ["Allow", "Keep the current mode"])
        mid, ts = msg.id, msg.ts
    await steer.set_awaiting(rid, True, message_id=mid, asked_at=ts, question="Raise to full?")
    return mid


async def _set_active(sid: str, rid: str) -> None:
    async with session_scope() as s:
        await sessions_repo.set_active_run(s, sid, rid)


from app.main import app  # noqa: E402


def _session(c: TestClient, name: str) -> str:
    return c.post("/api/v1/sessions", json={"name": name, "client": "QA", "scope": ["*.t"],
                                            "targets": ["https://t"]}).json()["id"]


def test_waiting_run_is_reported_and_cleared_on_stop():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Waiting A")
        rid = c.portal.call(_new_run, sid, "running")
        c.portal.call(_set_active, sid, rid)
        assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None

        mid = c.portal.call(_ask, rid)
        wait = c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"]
        assert wait["messageId"] == mid
        assert wait["question"] == "Raise to full?"
        assert wait["askedAt"]
        listed = {r["id"]: r for r in c.get(f"/api/v1/sessions/{sid}/runs").json()}
        assert listed[rid]["waitingForOperator"]["messageId"] == mid
        recent = {r["id"]: r for r in c.get("/api/v1/runs/recent?limit=50").json()}
        assert recent[rid]["waitingForOperator"]["messageId"] == mid
        assert c.get(f"/api/v1/sessions/{sid}").json()["waitingRunId"] == rid
        assert c.get(f"/api/v1/sessions/{sid}").json()["waitingForOperator"]["messageId"] == mid
        sessions = {x["id"]: x for x in c.get("/api/v1/sessions").json()}
        assert sessions[sid]["waitingRunId"] == rid

        assert c.post(f"/api/v1/runs/{rid}/stop").status_code == 200
        assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None
        assert c.get(f"/api/v1/sessions/{sid}").json()["waitingRunId"] is None
        assert c.portal.call(steer.is_awaiting, rid) is False


def test_answering_in_chat_clears_the_wait():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Waiting B")
        rid = c.portal.call(_new_run, sid, "running")
        c.portal.call(_ask, rid)
        assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is not None

        assert c.post(f"/api/v1/runs/{rid}/chat", json={"text": "Allow"}).status_code == 200
        assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None


def test_a_finished_run_is_never_reported_as_waiting():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Waiting C")
        rid = c.portal.call(_new_run, sid, "completed")
        c.portal.call(_ask, rid)
        try:
            assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"] is None
        finally:
            c.portal.call(steer.set_awaiting, rid, False)


def test_a_waiting_run_that_is_not_the_active_run_still_marks_the_session():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Waiting D")
        active = c.portal.call(_new_run, sid, "completed")
        reopened = c.portal.call(_new_run, sid, "running")
        c.portal.call(_set_active, sid, active)
        mid = c.portal.call(_ask, reopened)
        try:
            body = c.get(f"/api/v1/sessions/{sid}").json()
            assert body["waitingRunId"] == reopened
            assert body["waitingForOperator"]["messageId"] == mid
        finally:
            c.portal.call(steer.set_awaiting, reopened, False)


async def _ask_again(rid: str) -> None:
    await steer.set_awaiting(rid, True, message_id="msg-next", asked_at="2099-01-01T00:01:00+00:00",
                             question="And the next one?")


def test_answering_keeps_a_newer_question_that_was_asked_meanwhile():
    asyncio.run(_boot())
    with TestClient(app) as c:
        c.portal.call(_fresh_redis)
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _session(c, "Waiting E")
        rid = c.portal.call(_new_run, sid, "running")
        c.portal.call(_ask, rid)
        token = c.portal.call(steer.awaiting_token, rid)
        c.portal.call(_ask_again, rid)
        c.portal.call(steer.clear_awaiting_if, rid, token)
        try:
            assert c.get(f"/api/v1/runs/{rid}").json()["waitingForOperator"]["messageId"] == "msg-next"
        finally:
            c.portal.call(steer.set_awaiting, rid, False)
