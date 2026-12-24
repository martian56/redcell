import asyncio
import uuid

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import Event, Run, Session
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import memory as memory_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from sqlalchemy import delete


def _db(coro):
    async def go():
        await engine.dispose(close=False)
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.fixture(autouse=True)
def _account():
    _db(seed.bootstrap())


def _login(c):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


def test_knowledge_is_listed_by_origin_and_read_by_id():
    tag = f"origin-{uuid.uuid4().hex[:8]}"

    async def add():
        async with session_scope() as s:
            rows = {}
            for origin, source in (("learned", "run"), ("imported", "owasp-wstg"), ("operator", None)):
                row = await memory_repo.create_knowledge(s, {"content": origin, "category": tag, "source": source,
                                                             "source_sessions": ["ses-1"] if source == "run" else []})
                rows[origin] = row.id
            return rows

    async def remove(ids):
        async with session_scope() as s:
            for kid in ids:
                await memory_repo.delete_knowledge(s, kid)

    ids = _db(add())
    try:
        with TestClient(app) as c:
            _login(c)
            for origin, kid in ids.items():
                rows = c.get("/api/v1/memory/knowledge", params={"category": tag, "origin": origin}).json()
                assert [r["id"] for r in rows] == [kid]
            assert len(c.get("/api/v1/memory/knowledge", params={"category": tag}).json()) == 3
            assert c.get("/api/v1/memory/knowledge", params={"origin": "other"}).status_code == 422
            one = c.get(f"/api/v1/memory/knowledge/{ids['learned']}").json()
            assert (one["source"], one["sourceSessions"]) == ("run", ["ses-1"])
            assert c.get("/api/v1/memory/knowledge/ke-missing").status_code == 404
    finally:
        _db(remove(ids.values()))


def test_session_events_cover_every_run_and_can_be_filtered():
    async def add():
        async with session_scope() as s:
            ses = await sessions_repo.create(s, {"name": "Events", "client": "C", "scope": [], "targets": []})
            for name in ("one", "two"):
                run = await runs_repo.create(s, {"session_id": ses.id, "name": name, "status": "completed",
                                                 "model": "m"})
                await events_repo.record(s, run.id, "orchestrator", "knowledge", name)
                await events_repo.record(s, run.id, "orchestrator", "tool", "ls")
            return ses.id

    async def remove(sid):
        async with session_scope() as s:
            rids = [r.id for r in await runs_repo.list_for_session(s, sid)]
            await s.execute(delete(Event).where(Event.run_id.in_(rids)))
            await s.execute(delete(Run).where(Run.session_id == sid))
            await s.execute(delete(Session).where(Session.id == sid))

    sid = _db(add())
    try:
        with TestClient(app) as c:
            _login(c)
            rows = c.get(f"/api/v1/sessions/{sid}/events", params={"type": "knowledge"}).json()
            assert sorted(r["text"] for r in rows) == ["one", "two"]
            assert len(c.get(f"/api/v1/sessions/{sid}/events").json()) == 4
            assert c.get("/api/v1/sessions/ses-missing/events").status_code == 404
    finally:
        _db(remove(sid))


def test_the_learning_switch_is_on_by_default_and_saved():
    with TestClient(app) as c:
        _login(c)
        settings = c.get("/api/v1/settings").json()
        assert settings["execution"]["learnFromRuns"] is True
        changed = {**settings, "execution": {**settings["execution"], "learnFromRuns": False}}
        try:
            assert c.post("/api/v1/settings", json=changed).json()["execution"]["learnFromRuns"] is False
            assert c.get("/api/v1/settings").json()["execution"]["learnFromRuns"] is False
        finally:
            c.post("/api/v1/settings", json=settings)
