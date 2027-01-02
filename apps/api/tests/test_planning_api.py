"""New sessions start as a planning chat. Drafts, the settings they carry, and the start gate."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from redcell_core import queue, seed
from redcell_core.db import engine, session_scope
from redcell_core.engine.planning import settings as draft
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


from app.main import app  # noqa: E402


@pytest.fixture
def enqueued(monkeypatch):
    jobs = []

    async def fake_enqueue(func, *args, job_id=None):
        jobs.append((func, *args))

    monkeypatch.setattr(queue, "enqueue", fake_enqueue)
    return jobs


@pytest.fixture
def startable(monkeypatch):
    real = draft.start_problems

    def without_keys(snap, catalog, *, has_app_file):
        return [p for p in real(snap, catalog, has_app_file=has_app_file) if "API key" not in p]

    monkeypatch.setattr(draft, "start_problems", without_keys)


def _login(c):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


async def _pend_confirm(rid):
    async with session_scope() as s:
        card = await chat_repo.create(s, rid, "assistant", "", card={"type": "start", "summary": "Go", "values": {}})
        await runs_repo.merge_planner(s, rid, {"confirm": {"messageId": card.id}})


async def _planner_says(rid, text):
    async with session_scope() as s:
        await chat_repo.create(s, rid, "assistant", text)


async def _planner(rid):
    async with session_scope() as s:
        return dict((await runs_repo.get(s, rid)).planner or {})


async def _assistant_lines(rid):
    async with session_scope() as s:
        return [m.text for m in await chat_repo.list_for_run(s, rid) if m.role == "assistant"]


def _ready(c, sid):
    r = c.patch(f"/api/v1/sessions/{sid}", json={"kind": "network", "scope": ["app.acme.com"],
                                                 "targets": ["https://app.acme.com"]})
    assert r.status_code == 200, r.text


def test_first_message_creates_a_planning_draft(enqueued):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/sessions/draft", json={"text": "Pentest https://app.acme.com, we own it"})
        assert r.status_code == 200, r.text
        session = r.json()
        assert session["status"] == "planning" and session["name"] == "Acme assessment"
        rid = session["activeRunId"]
        run = c.get(f"/api/v1/runs/{rid}").json()
        assert run["kind"] == "planning" and run["status"] == "planning" and run["name"] == "Planning"
        chat = c.get(f"/api/v1/sessions/{session['id']}/chat").json()
        assert [(m["role"], m["text"]) for m in chat] == [("operator", "Pentest https://app.acme.com, we own it")]
        assert ("plan_turn", rid) in enqueued
        listed = c.get("/api/v1/sessions?status=planning").json()
        assert session["id"] in [x["id"] for x in listed]
        assert rid not in [x["id"] for x in c.get("/api/v1/runs/recent?limit=50").json()]

        empty = c.post("/api/v1/sessions/draft", json={}).json()
        assert empty["name"] == "New session" and empty["status"] == "planning"
        assert c.get(f"/api/v1/sessions/{empty['id']}/chat").json() == []
        assert c.delete(f"/api/v1/sessions/{empty['id']}").status_code == 204
        assert c.delete(f"/api/v1/sessions/{session['id']}").status_code == 204


def test_settings_change_through_patch_with_reasons(enqueued):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        sid = c.post("/api/v1/sessions/draft", json={"text": "hi"}).json()["id"]
        r = c.patch(f"/api/v1/sessions/{sid}", json={"kind": "osint", "targets": ["Jane Doe"], "client": "Acme",
                                                     "noiseProfile": "quiet", "interceptionMode": "supervised",
                                                     "source": "", "serverId": None, "model": ""})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["kind"] == "osint" and body["targets"] == ["Jane Doe"] and body["noiseProfile"] == "quiet"
        for bad, needle in (({"kind": "web"}, "Type must be"), ({"serverId": "srv-missing"}, "no execution server"),
                            ({"model": "no-such-model"}, "not available"), ({"noiseProfile": "loud"}, "noise"),
                            ({"servers": [{"serverId": "srv-missing", "role": "pivot"}]}, "no server"),
                            ({"status": "active"}, "still planning")):
            r = c.patch(f"/api/v1/sessions/{sid}", json=bad)
            assert r.status_code == 422 and needle in r.json()["detail"], (bad, r.text)
        assert c.patch(f"/api/v1/sessions/{sid}", json={"kind": "network", "targets": ["not a host!"]}).status_code == 422
        r = c.patch(f"/api/v1/sessions/{sid}", json={"provider": "ollama", "model": "text-model"})
        assert r.status_code == 200, r.text
        saved = c.get(f"/api/v1/sessions/{sid}").json()
        assert (saved["provider"], saved["model"]) == ("ollama", "text-model")
        assert c.patch(f"/api/v1/sessions/{sid}", json={"status": "archived"}).json()["status"] == "archived"
        c.delete(f"/api/v1/sessions/{sid}")


def test_start_validates_then_starts_once(enqueued, startable):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "go"}).json()
        sid, planning_id = session["id"], session["activeRunId"]
        r = c.post(f"/api/v1/sessions/{sid}/start")
        assert r.status_code == 422 and "scope" in r.json()["detail"] and "target" in r.json()["detail"]
        assert c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "x", "model": "kimi-k3"}).status_code == 409

        _ready(c, sid)
        r = c.post(f"/api/v1/sessions/{sid}/start")
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["session"]["status"] == "active" and out["run"]["kind"] == "engagement"
        assert out["session"]["activeRunId"] == out["run"]["id"] and out["run"]["name"].startswith("Run 1, ")
        assert ("run_engagement", out["run"]["id"]) in enqueued
        assert c.get(f"/api/v1/runs/{planning_id}").json()["status"] == "completed"
        assert c.post(f"/api/v1/sessions/{sid}/start").status_code == 409
        recent = [x["id"] for x in c.get("/api/v1/runs/recent?limit=50").json()]
        assert out["run"]["id"] in recent and planning_id not in recent
        c.delete(f"/api/v1/sessions/{sid}")


def test_the_first_run_is_named_from_the_brief(enqueued, startable):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        sid = c.post("/api/v1/sessions/draft", json={"text": "go"}).json()["id"]
        _ready(c, sid)
        brief = "Review the login and password reset flow\nof the customer portal, read only"
        assert c.patch(f"/api/v1/sessions/{sid}", json={"brief": brief}).status_code == 200
        out = c.post(f"/api/v1/sessions/{sid}/start").json()
        assert out["run"]["name"] == "Review the login and password reset..."
        c.delete(f"/api/v1/sessions/{sid}")


def test_only_an_operator_confirmation_of_a_pending_card_starts_from_chat(enqueued, startable):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "plan it"}).json()
        sid, rid = session["id"], session["activeRunId"]
        _ready(c, sid)

        assert c.post(f"/api/v1/runs/{rid}/chat", json={"text": "yes"}).status_code == 200
        assert c.get(f"/api/v1/sessions/{sid}").json()["status"] == "planning"
        assert enqueued[-1] == ("plan_turn", rid)

        c.portal.call(_pend_confirm, rid)
        c.post(f"/api/v1/runs/{rid}/chat", json={"text": "Wait, add the API host first"})
        assert c.get(f"/api/v1/sessions/{sid}").json()["status"] == "planning"
        assert "confirm" not in c.portal.call(_planner, rid)
        assert c.post(f"/api/v1/runs/{rid}/chat", json={"text": "/start"}).status_code == 200
        assert c.get(f"/api/v1/sessions/{sid}").json()["status"] == "planning"

        c.portal.call(_pend_confirm, rid)
        c.patch(f"/api/v1/sessions/{sid}", json={"targets": []})
        c.post(f"/api/v1/runs/{rid}/chat", json={"text": "yes, start it"})
        assert c.get(f"/api/v1/sessions/{sid}").json()["status"] == "planning"
        assert any("cannot start yet" in t and "target" in t for t in c.portal.call(_assistant_lines, rid))

        _ready(c, sid)
        c.portal.call(_pend_confirm, rid)
        c.portal.call(_planner_says, rid, "A confirmation card is waiting for you.")
        assert c.post(f"/api/v1/runs/{rid}/chat", json={"text": "Yes, start it."}).status_code == 200
        after = c.get(f"/api/v1/sessions/{sid}").json()
        assert after["status"] == "active" and after["activeRunId"] != rid
        assert enqueued[-1] == ("run_engagement", after["activeRunId"])
        assert c.post(f"/api/v1/runs/{rid}/chat", json={"playbooks": ["x"], "text": "a"}).status_code == 422
        c.delete(f"/api/v1/sessions/{sid}")


def test_old_planner_route_is_gone():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        assert c.post("/api/v1/sessions/draft/chat", json={"messages": []}).status_code in (404, 405)


def test_retry_answers_the_unanswered_message_again(enqueued, startable):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "plan it"}).json()
        sid, rid = session["id"], session["activeRunId"]
        enqueued.clear()
        assert c.post(f"/api/v1/runs/{rid}/planning/retry").status_code == 204
        assert enqueued == [("plan_turn", rid)]
        _ready(c, sid)
        started = c.post(f"/api/v1/sessions/{sid}/start").json()
        assert c.post(f"/api/v1/runs/{rid}/planning/retry").status_code == 409
        assert c.post(f"/api/v1/runs/{started['run']['id']}/planning/retry").status_code == 404
        c.delete(f"/api/v1/sessions/{sid}")


class _ScriptedLlm:
    def __init__(self, script):
        from redcell_core.schemas import LlmSettings
        self.script = list(script)
        self.cfg = LlmSettings(provider="moonshot", model="kimi-k3", api_key="sk-test")
        self.fallbacks = []

    async def complete(self, messages, tools=None, tool_choice="auto"):
        return self.script.pop(0) if self.script else {"role": "assistant", "content": "Done."}


async def _planner_turn(rid, script):
    from redcell_core.engine.planning.runner import PlanningRunner

    class _Bus:
        async def publish(self, *a):
            pass

        async def publish_json(self, *a):
            pass

    r = PlanningRunner(_Bus(), rid)
    r.llm = _ScriptedLlm(script)
    await r.turn()


def test_yes_after_a_start_card_and_trailing_text_starts_the_run(enqueued, startable, monkeypatch):
    from redcell_core.config import settings
    monkeypatch.setattr(settings, "run_mode", "live")
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "Test https://app.acme.com. Then start it."}).json()
        sid, rid = session["id"], session["activeRunId"]
        _ready(c, sid)
        c.portal.call(_planner_turn, rid, [
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "name": "request_start", "arguments": '{"summary": "Test the app."}'}]},
            {"role": "assistant", "content": "Updated: noise profile quiet."},
            {"role": "assistant", "content": "A confirmation card is waiting for you."},
        ])
        assert c.get(f"/api/v1/sessions/{sid}").json()["status"] == "planning"
        assert c.post(f"/api/v1/runs/{rid}/chat", json={"text": "yes"}).status_code == 200
        after = c.get(f"/api/v1/sessions/{sid}").json()
        assert after["status"] == "active" and after["activeRunId"] != rid
        assert enqueued[-1] == ("run_engagement", after["activeRunId"])
        c.delete(f"/api/v1/sessions/{sid}")


def test_messages_sent_while_the_planner_answers_are_queued(enqueued):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "plan it"}).json()
        sid, rid = session["id"], session["activeRunId"]
        two, three = (c.post(f"/api/v1/runs/{rid}/chat", json={"text": t}).json() for t in ("two", "three"))
        assert two["queued"] and three["queued"]
        assert enqueued[-1] == ("plan_turn", rid)
        assert [m["text"] for m in c.get(f"/api/v1/runs/{rid}/chat").json()] == ["plan it"]
        waiting = c.get(f"/api/v1/runs/{rid}/chat/queue").json()
        assert [(m["id"], m["text"]) for m in waiting] == [(two["id"], "two"), (three["id"], "three")]
        assert c.delete(f"/api/v1/runs/{rid}/chat/queue/{two['id']}").status_code == 204
        assert c.delete(f"/api/v1/runs/{rid}/chat/queue/{two['id']}").status_code == 409
        assert [m["text"] for m in c.get(f"/api/v1/runs/{rid}/chat/queue").json()] == ["three"]
        c.delete(f"/api/v1/sessions/{sid}")


def test_a_message_to_an_idle_planner_is_not_queued(enqueued):
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "plan it"}).json()
        sid, rid = session["id"], session["activeRunId"]
        c.portal.call(_planner_says, rid, "The model failed.")
        sent = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "try this"}).json()
        assert sent["queued"] is False
        assert c.get(f"/api/v1/runs/{rid}/chat/queue").json() == []
        c.delete(f"/api/v1/sessions/{sid}")


def test_queued_messages_go_to_the_run_when_planning_ends(enqueued, startable, monkeypatch):
    from redcell_core import steer
    steered = []

    async def keep(run_id, text, **kwargs):
        steered.append((run_id, text))
        return True

    monkeypatch.setattr(steer, "push_steer", keep)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "plan it"}).json()
        sid, rid = session["id"], session["activeRunId"]
        _ready(c, sid)
        for text in ("skip the blog", "start with the login"):
            c.post(f"/api/v1/runs/{rid}/chat", json={"text": text})
        run_id = c.post(f"/api/v1/sessions/{sid}/start").json()["run"]["id"]
        assert steered == [(run_id, "skip the blog"), (run_id, "start with the login")]
        assert c.get(f"/api/v1/runs/{rid}/chat/queue").json() == []
        assert [m["text"] for m in c.get(f"/api/v1/runs/{run_id}/chat").json()] == [t for _, t in steered]
        c.delete(f"/api/v1/sessions/{sid}")


def test_send_now_reorders_the_queue_and_stops_the_current_reply(enqueued, monkeypatch):
    from redcell_core import steer
    stopped = []

    async def stop(run_id, message_id):
        stopped.append(message_id)
        return True

    monkeypatch.setattr(steer, "stop_reply", stop)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        session = c.post("/api/v1/sessions/draft", json={"text": "plan it"}).json()
        sid, rid = session["id"], session["activeRunId"]
        first = c.get(f"/api/v1/runs/{rid}/chat").json()[0]["id"]
        ids = {t: c.post(f"/api/v1/runs/{rid}/chat", json={"text": t}).json()["id"] for t in ("two", "three", "four")}
        assert c.post(f"/api/v1/runs/{rid}/chat/queue/{ids['four']}/send").status_code == 204
        assert stopped == [first] and enqueued[-1] == ("plan_turn", rid)
        assert [m["text"] for m in c.get(f"/api/v1/runs/{rid}/chat/queue").json()] == ["four", "two", "three"]
        assert c.post(f"/api/v1/runs/{rid}/chat/queue/msg-gone/send").status_code == 409
        assert c.post(f"/api/v1/runs/{rid}/chat/stop", json={"messageId": ids["two"]}).status_code == 409
        assert c.post(f"/api/v1/runs/{rid}/chat/stop", json={"messageId": first}).status_code == 204
        assert stopped == [first, first]
        c.delete(f"/api/v1/sessions/{sid}")
