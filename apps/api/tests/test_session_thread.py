"""A session reads as one thread: session-wide chat, run summaries with counts,
no overlapping live runs, and switching the session's active run."""

import asyncio

from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import runs as runs_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _seed_messages(rid: str, texts: list[str]) -> None:
    async with session_scope() as s:
        for t in texts:
            await chat_repo.create(s, rid, "operator", t)


async def _seed_finding(sid: str, rid: str) -> None:
    async with session_scope() as s:
        await findings_repo.create(s, {"session_id": sid, "run_id": rid, "title": "XSS",
                                       "severity": "high", "location": "https://t/a"})


async def _set_status(rid: str, status: str) -> None:
    async with session_scope() as s:
        await runs_repo.set_status(s, rid, status)


from app.main import app  # noqa: E402


def _new_session(c: TestClient, name: str) -> str:
    return c.post("/api/v1/sessions", json={"name": name, "client": "QA", "scope": ["*.t"],
                                            "targets": ["https://t"]}).json()["id"]


def _new_run(c: TestClient, sid: str, name: str):
    return c.post(f"/api/v1/sessions/{sid}/runs", json={"name": name, "model": "kimi-k3"})


def test_session_thread():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = _new_session(c, "Thread")

        first = _new_run(c, sid, "first")
        assert first.status_code == 200
        r1 = first.json()["id"]

        blocked = _new_run(c, sid, "second")
        assert blocked.status_code == 409
        assert "in progress" in blocked.json()["detail"]

        c.portal.call(_seed_messages, r1, ["one", "two"])
        c.portal.call(_seed_finding, sid, r1)

        for status in ("running", "paused"):
            c.portal.call(_set_status, r1, status)
            assert _new_run(c, sid, "second").status_code == 409

        assert c.post(f"/api/v1/runs/{r1}/stop").status_code == 200
        second = _new_run(c, sid, "second")
        assert second.status_code == 200
        r2 = second.json()["id"]
        assert c.get(f"/api/v1/sessions/{sid}").json()["activeRunId"] == r2
        c.portal.call(_seed_messages, r2, ["three"])

        chat = c.get(f"/api/v1/sessions/{sid}/chat")
        assert chat.status_code == 200
        assert [(m["text"], m["runId"]) for m in chat.json()] == [("one", r1), ("two", r1), ("three", r2)]
        assert [m["text"] for m in c.get(f"/api/v1/sessions/{sid}/chat?limit=1&offset=1").json()] == ["two"]
        assert [m["text"] for m in c.get(f"/api/v1/sessions/{sid}/chat?q=thr").json()] == ["three"]
        assert c.get(f"/api/v1/sessions/{sid}/chat?role=assistant").json() == []
        assert c.get("/api/v1/sessions/ses-nope/chat").status_code == 404

        runs = c.get(f"/api/v1/sessions/{sid}/runs").json()
        assert [r["id"] for r in runs] == [r2, r1]
        by_id = {r["id"]: r for r in runs}
        assert (by_id[r1]["findingCount"], by_id[r1]["messageCount"]) == (1, 2)
        assert (by_id[r2]["findingCount"], by_id[r2]["messageCount"]) == (0, 1)
        got = c.get(f"/api/v1/runs/{r1}").json()
        assert (got["findingCount"], got["messageCount"]) == (1, 2)

        assert c.post(f"/api/v1/sessions/{sid}/active-run", json={"runId": r1}).status_code == 409
        assert c.post(f"/api/v1/sessions/{sid}/active-run", json={"runId": r2}).json()["activeRunId"] == r2

        c.portal.call(_set_status, r2, "completed")
        switched = c.post(f"/api/v1/sessions/{sid}/active-run", json={"runId": r1})
        assert switched.status_code == 200 and switched.json()["activeRunId"] == r1
        assert c.get(f"/api/v1/sessions/{sid}").json()["activeRunId"] == r1

        other = _new_session(c, "Other")
        foreign = _new_run(c, other, "x").json()["id"]
        assert c.post(f"/api/v1/sessions/{sid}/active-run", json={"runId": foreign}).status_code == 404
        assert c.post(f"/api/v1/sessions/{sid}/active-run", json={"runId": "run-nope"}).status_code == 404
        assert c.post("/api/v1/sessions/ses-nope/active-run", json={"runId": r1}).status_code == 404
