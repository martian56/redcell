"""Playbooks attached to an operator message: validated against the loaded playbooks and the
session kind, stored with the message, and handed on with the steer."""

import asyncio
from urllib.parse import quote

from app.main import app  # noqa: E402
from app.routers import resources
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import SkillRecord
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.skills import clear_cache
from sqlalchemy import delete

SQLI = "SQL injection testing"
SECRETS = "Secrets and credentials in source code"


async def _make_run(status: str, kind: str = "general") -> str:
    await seed.bootstrap()
    async with session_scope() as s:
        await s.execute(delete(SkillRecord))
        ses = await sessions_repo.create(s, {"name": "ChatPlaybooks", "client": "QA", "kind": kind,
                                             "scope": ["*.t"], "targets": ["https://t"],
                                             "status": "active"})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "assess",
                                         "status": status, "model": "kimi-k3"})
        rid = run.id
    await engine.dispose()
    clear_cache()
    return rid


def _client_with_run(monkeypatch, status: str, kind: str = "general"):
    spawned: list[dict] = []

    def fake_answer_chat(rid, text, **kwargs):
        spawned.append({"rid": rid, "text": text, **kwargs})

        async def noop():
            return None
        return noop()

    monkeypatch.setattr(resources, "_answer_chat", fake_answer_chat)
    rid = asyncio.run(_make_run(status, kind))
    return rid, spawned


def _login(c: TestClient):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


def test_attached_playbooks_are_stored_and_passed_on(monkeypatch):
    rid, spawned = _client_with_run(monkeypatch, "running")
    with TestClient(app) as c:
        _login(c)
        r = c.post(f"/api/v1/runs/{rid}/chat",
                   json={"text": "test the login form", "playbooks": ["sql-injection-testing", SQLI]})
        assert r.status_code == 200, r.text
        assert r.json()["playbooks"] == [SQLI]
        history = c.get(f"/api/v1/runs/{rid}/chat").json()
    assert history[-1]["playbooks"] == [SQLI]
    assert spawned and spawned[-1]["playbooks"] == [SQLI]


def test_message_without_playbooks_stores_none(monkeypatch):
    rid, _ = _client_with_run(monkeypatch, "running")
    with TestClient(app) as c:
        _login(c)
        r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "status?"})
        assert r.status_code == 200
        assert r.json().get("playbooks") is None


def test_unknown_playbook_is_rejected(monkeypatch):
    rid, spawned = _client_with_run(monkeypatch, "running")
    with TestClient(app) as c:
        _login(c)
        r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": ["no-such-playbook"]})
        assert r.status_code == 422
        assert r.json()["detail"] == "Unknown playbook: no-such-playbook"
        assert c.get(f"/api/v1/runs/{rid}/chat").json() == []
    assert spawned == []


def test_playbook_for_another_kind_is_rejected(monkeypatch):
    rid, _ = _client_with_run(monkeypatch, "running", kind="code")
    with TestClient(app) as c:
        _login(c)
        bad = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": [SQLI]})
        assert bad.status_code == 422
        assert bad.json()["detail"] == f"The {SQLI} playbook does not apply to code sessions"
        ok = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": [SECRETS]})
        assert ok.status_code == 200
        assert ok.json()["playbooks"] == [SECRETS]


def test_disabled_playbook_is_rejected(monkeypatch):
    rid, _ = _client_with_run(monkeypatch, "running")
    with TestClient(app) as c:
        _login(c)
        assert c.patch(f"/api/v1/skills/{quote(SQLI)}", json={"enabled": False}).status_code == 200
        try:
            r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": [SQLI]})
            assert r.status_code == 422
        finally:
            c.patch(f"/api/v1/skills/{quote(SQLI)}", json={"enabled": True})


def test_live_run_steer_carries_playbooks(monkeypatch):
    steers: list[dict] = []

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        steers.append({"text": text, "playbooks": playbooks})
        return True

    async def fake_pub(channel, payload):
        return None

    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)

    async def body():
        rid = await _make_run("running")
        await resources._answer_chat(rid, "test the login form", playbooks=[SQLI])
        await engine.dispose()

    asyncio.run(body())
    assert steers == [{"text": "test the login form", "playbooks": [SQLI]}]


def test_finished_run_reopens_with_playbooks_without_asking_the_model(monkeypatch):
    calls = {"answer": 0, "steers": [], "enqueued": []}

    async def fake_answer(rid, text):
        calls["answer"] += 1
        return {"kind": "reply", "text": "should not be called"}

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        calls["steers"].append({"text": text, "playbooks": playbooks})
        return True

    async def fake_pub(channel, payload):
        return None

    async def fake_enqueue(job, rid):
        calls["enqueued"].append(job)

    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", fake_answer)
    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)
    monkeypatch.setattr(resources.queue, "enqueue", fake_enqueue)

    async def body():
        rid = await _make_run("completed")
        await resources._answer_chat(rid, "now test the search box", playbooks=[SQLI])
        async with session_scope() as s:
            rows = await chat_repo.list_for_run(s, rid, role="assistant")
        await engine.dispose()
        return [r.text for r in rows]

    texts = asyncio.run(body())
    assert calls["answer"] == 0
    assert calls["steers"] == [{"text": "now test the search box", "playbooks": [SQLI]}]
    assert calls["enqueued"] == ["run_engagement"]
    assert texts == [f"Reopening the run with the {SQLI} playbook."]


def test_send_fails_with_503_when_the_steer_is_not_kept(monkeypatch):
    rid, spawned = _client_with_run(monkeypatch, "running")

    async def lost_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        return False

    monkeypatch.setattr(resources.steer, "push_steer", lost_push)
    with TestClient(app) as c:
        _login(c)
        r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": [SQLI]})
        assert r.status_code == 503
        assert r.json()["detail"] == "The message could not be queued for the run. Please send it again."
        assert c.get(f"/api/v1/runs/{rid}/chat").json() == []
    assert spawned == []


def test_send_to_a_finished_run_with_playbooks_queues_before_answering(monkeypatch):
    rid, spawned = _client_with_run(monkeypatch, "completed")
    with TestClient(app) as c:
        _login(c)
        r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": [SQLI]})
        assert r.status_code == 200
    assert spawned[-1]["queued"] is True


def _lost_steer_setup(monkeypatch, answer_kind: str = "continue"):
    calls = {"enqueued": [], "controls": []}

    async def lost_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        return False

    async def fake_answer(rid, text):
        return {"kind": answer_kind, "instruction": text, "text": "On it."}

    async def fake_pub(channel, payload):
        calls["controls"].append(payload)

    async def fake_enqueue(job, rid):
        calls["enqueued"].append(job)

    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", fake_answer)
    monkeypatch.setattr(resources.steer, "push_steer", lost_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)
    monkeypatch.setattr(resources.queue, "enqueue", fake_enqueue)
    return calls


def test_lost_steer_does_not_reopen_a_finished_run(monkeypatch):
    calls = _lost_steer_setup(monkeypatch)

    async def body():
        rid = await _make_run("completed")
        await resources._answer_chat(rid, "keep going", playbooks=[SQLI])
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
            rows = await chat_repo.list_for_run(s, rid, role="assistant")
        await engine.dispose()
        return run.status, [r.text for r in rows]

    status, texts = asyncio.run(body())
    assert status == "completed"
    assert calls["enqueued"] == []
    assert texts == ["The message could not be queued for the run. Please send it again."]


def test_lost_steer_does_not_wake_a_live_run_or_promise_a_paused_one(monkeypatch):
    calls = _lost_steer_setup(monkeypatch)

    async def body():
        live = await _make_run("running")
        await resources._answer_chat(live, "go")
        paused = await _make_run("paused")
        await resources._answer_chat(paused, "go")
        async with session_scope() as s:
            texts = [r.text for r in await chat_repo.list_for_run(s, paused, role="assistant")]
        await engine.dispose()
        return texts

    texts = asyncio.run(body())
    assert not any(p.get("action") for p in calls["controls"])
    assert texts == ["The message could not be queued for the run. Please send it again."]


def test_queued_message_is_not_queued_twice(monkeypatch):
    pushes: list[str] = []

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        pushes.append(text)
        return True

    async def fake_pub(channel, payload):
        return None

    async def fake_enqueue(job, rid):
        return None

    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)
    monkeypatch.setattr(resources.queue, "enqueue", fake_enqueue)

    async def body():
        rid = await _make_run("completed")
        await resources._answer_chat(rid, "go", playbooks=[SQLI], queued=True)
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
        await engine.dispose()
        return run.status

    assert asyncio.run(body()) == "running"
    assert pushes == []


def test_playbooks_are_not_queued_for_a_run_with_no_tokens_left(monkeypatch):
    rid, spawned = _client_with_run(monkeypatch, "stopped")
    steers: list[str] = []

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        steers.append(text)
        return True

    async def spend():
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
            run.tokens, run.budget_tokens = 160, 100
        await engine.dispose()

    asyncio.run(spend())
    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    with TestClient(app) as c:
        _login(c)
        r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "go", "playbooks": [SQLI]})
        assert r.status_code == 200
    assert steers == []
    assert spawned and spawned[-1]["queued"] is False
