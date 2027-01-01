import asyncio
import uuid

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.embedding_scores import Embedding
from redcell_core.models import EngagementMemory, Event, KnowledgeEntry, Run, Session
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


def test_editing_only_the_tags_keeps_the_vector(monkeypatch):
    embedded = []

    async def new_embedding(text):
        embedded.append(text)
        return Embedding([0.0, 1.0], "new-model")

    monkeypatch.setattr("app.routers.memory._embed", new_embedding)

    async def add(embedding=Embedding([1.0, 0.0], "vec-model")):
        async with session_scope() as s:
            row = await memory_repo.create_knowledge(s, {"content": "same text", "tags": ["old"],
                                                         "embedding": embedding})
            return row.id

    async def read(kid):
        async with session_scope() as s:
            row = await memory_repo.get_knowledge(s, kid)
            return row.content, row.tags, row.embedding_model, list(row.embedding) if row.embedding is not None else None

    async def remove(kid):
        async with session_scope() as s:
            await memory_repo.delete_knowledge(s, kid)

    kid = _db(add())
    try:
        with TestClient(app) as c:
            _login(c)
            body = {"content": "same text", "tags": ["new"]}
            assert c.put(f"/api/v1/memory/knowledge/{kid}", json=body).status_code == 200
            assert _db(read(kid)) == ("same text", ["new"], "vec-model", [1.0, 0.0])
            assert embedded == []
            assert c.put(f"/api/v1/memory/knowledge/{kid}", json={"content": "other text"}).status_code == 200
            assert _db(read(kid)) == ("other text", ["new"], "new-model", [0.0, 1.0])
            assert embedded == ["other text"]
        bare = _db(add(None))
        try:
            assert _db(read(bare))[2:] == (None, None)
            with TestClient(app) as c:
                _login(c)
                assert c.put(f"/api/v1/memory/knowledge/{bare}", json={"content": "same text"}).status_code == 200
            assert _db(read(bare)) == ("same text", ["old"], "new-model", [0.0, 1.0])
            assert embedded == ["other text", "same text"]
        finally:
            _db(remove(bare))
    finally:
        _db(remove(kid))


def test_lists_can_be_paged_to_the_end_and_say_how_many_rows_there_are():
    tag = f"paging-{uuid.uuid4().hex[:8]}"
    now = "2026-12-01T09:00:00Z"

    async def add():
        async with session_scope() as s:
            for i in range(5):
                await memory_repo.create_knowledge(s, {"content": f"entry {i}", "category": tag, "created_at": now,
                                                       "source": "run" if i < 2 else None})
                await memory_repo.create_memory(s, {"session_id": tag, "run_id": f"run-{i}", "summary": f"run {i}",
                                                    "category": tag, "created_at": now})

    async def remove():
        async with session_scope() as s:
            await s.execute(delete(KnowledgeEntry).where(KnowledgeEntry.category == tag))
            await s.execute(delete(EngagementMemory).where(EngagementMemory.category == tag))

    _db(add())
    try:
        with TestClient(app) as c:
            _login(c)
            for name in ("knowledge", "engagements"):
                url = f"/api/v1/memory/{name}"
                seen = [r["id"] for offset in (0, 2, 4)
                        for r in c.get(url, params={"category": tag, "limit": 2, "offset": offset}).json()]
                assert len(seen) == len(set(seen)) == 5
                assert seen == sorted(seen)
                assert c.get(f"{url}/count", params={"category": tag}).json() == {"total": 5}
                assert c.get(f"{url}/count", params={"category": tag, "q": "3"}).json() == {"total": 1}
            count = "/api/v1/memory/knowledge/count"
            assert c.get(count, params={"category": tag, "origin": "learned"}).json() == {"total": 2}
            assert c.get(count, params={"origin": "other"}).status_code == 422
            engagements = "/api/v1/memory/engagements/count"
            assert c.get(engagements, params={"sessionId": tag}).json() == {"total": 5}
            assert c.get(engagements, params={"sessionId": "ses-missing"}).json() == {"total": 0}
    finally:
        _db(remove())


def test_engagement_summaries_are_filtered_by_session_id():
    tag = f"scoped-{uuid.uuid4().hex[:8]}"
    first, second = f"{tag}-a", f"{tag}-b"

    async def add():
        async with session_scope() as s:
            for sid, count in ((first, 2), (second, 3)):
                for i in range(count):
                    await memory_repo.create_memory(s, {"session_id": sid, "run_id": f"{sid}-run-{i}",
                                                        "summary": f"run {i}", "category": tag})

    async def remove():
        async with session_scope() as s:
            await s.execute(delete(EngagementMemory).where(EngagementMemory.category == tag))

    _db(add())
    try:
        with TestClient(app) as c:
            _login(c)
            rows = c.get("/api/v1/memory/engagements", params={"sessionId": first, "category": tag}).json()
            assert [r["sessionId"] for r in rows] == [first, first]
            count = c.get("/api/v1/memory/engagements/count", params={"sessionId": first, "category": tag})
            assert count.json() == {"total": 2}
    finally:
        _db(remove())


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


def test_engagements_list_each_tag_once_for_rows_saved_with_repeats():
    marker = f"tags-{uuid.uuid4().hex[:8]}"

    async def add():
        async with session_scope() as s:
            await memory_repo.create_memory(s, {"session_id": marker, "run_id": "run-1", "summary": "run",
                                                "category": marker, "tags": ["high", "info", "info", "high"]})

    async def remove():
        async with session_scope() as s:
            await s.execute(delete(EngagementMemory).where(EngagementMemory.category == marker))

    _db(add())
    try:
        with TestClient(app) as c:
            _login(c)
            rows = c.get("/api/v1/memory/engagements", params={"category": marker}).json()
            assert [r["tags"] for r in rows] == [["high", "info"]]
    finally:
        _db(remove())


def test_blank_content_and_a_confidence_outside_0_to_1_are_refused():
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/memory/knowledge", json={"content": "Check the login", "confidence": 0})
        assert r.status_code == 201, r.text
        kid = r.json()["id"]
        try:
            for bad in ({"content": ""}, {"content": "  "}, {"confidence": 50}, {"confidence": -3}):
                assert c.post("/api/v1/memory/knowledge", json={"content": "x", **bad}).status_code == 422, bad
                assert c.put(f"/api/v1/memory/knowledge/{kid}", json=bad).status_code == 422, bad
            r = c.put(f"/api/v1/memory/knowledge/{kid}", json={"confidence": 0.5})
            assert (r.json()["content"], r.json()["confidence"]) == ("Check the login", 0.5)
        finally:
            c.delete(f"/api/v1/memory/knowledge/{kid}")
