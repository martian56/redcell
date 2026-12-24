"""Chat routing by run state: a live run is steered (no assistant model call), a
paused run gets a notice, and a run that is not live is answered from the
orchestrator's own conversation via answer_run."""

import asyncio

import pytest
from app.routers import resources
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


async def _make_run(status: str) -> str:
    await seed.bootstrap()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "ChatRoute", "client": "QA",
                                             "scope": ["*.t"], "targets": ["https://t"],
                                             "status": "active"})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "assess",
                                         "status": status, "model": "kimi-k3"})
        return run.id


def test_message_to_running_run_steers_and_interrupts(monkeypatch):
    calls = {"answer": 0, "steers": [], "controls": []}

    async def fake_answer(rid, text):
        calls["answer"] += 1
        return {"kind": "reply", "text": "should not be called"}

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        calls["steers"].append({"text": text, "priority": priority})
        return True

    async def fake_pub(channel, payload):
        calls["controls"].append(payload)

    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", fake_answer)
    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)

    async def body():
        rid = await _make_run("running")
        await resources._answer_chat(rid, "escalate to root", priority=True)
        await engine.dispose()

    asyncio.run(body())
    assert calls["answer"] == 0
    assert calls["steers"] == [{"text": "escalate to root", "priority": True}]
    assert any(p.get("action") == "interrupt" for p in calls["controls"])


def test_plain_message_to_running_run_wakes_without_interrupting(monkeypatch):
    calls = {"steers": [], "controls": []}

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        calls["steers"].append(text)
        return True

    async def fake_pub(channel, payload):
        calls["controls"].append(payload)

    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)

    async def body():
        rid = await _make_run("running")
        await resources._answer_chat(rid, "what are you working on?")
        await engine.dispose()

    asyncio.run(body())
    assert calls["steers"] == ["what are you working on?"]
    assert [p.get("action") for p in calls["controls"]] == ["wake"]


def test_message_to_paused_run_gets_paused_notice(monkeypatch):
    calls = {"answer": 0, "steers": []}

    async def fake_answer(rid, text):
        calls["answer"] += 1
        return {"kind": "reply", "text": "should not be called"}

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        calls["steers"].append(text)
        return True

    async def fake_pub(channel, payload):
        return None

    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", fake_answer)
    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)

    async def body():
        rid = await _make_run("paused")
        await resources._answer_chat(rid, "pick this up later")
        async with session_scope() as s:
            rows = await chat_repo.list_for_run(s, rid, role="assistant")
        await engine.dispose()
        return [r.text for r in rows]

    texts = asyncio.run(body())
    assert calls["answer"] == 0
    assert calls["steers"] == ["pick this up later"]
    assert texts and "paused" in texts[0].lower()


def test_message_to_completed_run_calls_answer_run(monkeypatch):
    calls = {"answer": 0}

    async def fake_answer(rid, text):
        calls["answer"] += 1
        return {"kind": "reply", "text": "I finished enumerating; no root yet."}

    async def fake_pub(channel, payload):
        return None

    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", fake_answer)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)

    async def body():
        rid = await _make_run("completed")
        await resources._answer_chat(rid, "what did you find?")
        async with session_scope() as s:
            rows = await chat_repo.list_for_run(s, rid, role="assistant")
        await engine.dispose()
        return [r.text for r in rows]

    texts = asyncio.run(body())
    assert calls["answer"] == 1
    assert texts == ["I finished enumerating; no root yet."]


def _budget_setup(monkeypatch, answer):
    calls = {"answer": 0, "steers": [], "enqueued": [], "controls": []}

    async def fake_answer(rid, text):
        calls["answer"] += 1
        return answer

    async def fake_push(rid, text, *, attachments=None, priority=False, playbooks=None, message_id=None) -> bool:
        calls["steers"].append(text)
        return True

    async def fake_pub(channel, payload):
        if payload.get("action"):
            calls["controls"].append(payload["action"])

    async def fake_enqueue(job, rid):
        calls["enqueued"].append(job)

    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", fake_answer)
    monkeypatch.setattr(resources.steer, "push_steer", fake_push)
    monkeypatch.setattr(resources.bus, "publish_json", fake_pub)
    monkeypatch.setattr(resources.queue, "enqueue", fake_enqueue)
    return calls


def _chat_with_budget(text, *, tokens, budget_tokens, **kwargs):
    async def body():
        rid = await _make_run("stopped")
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
            run.tokens, run.budget_tokens = tokens, budget_tokens
        await resources._answer_chat(rid, text, **kwargs)
        async with session_scope() as s:
            status = (await runs_repo.get(s, rid)).status
            rows = await chat_repo.list_for_run(s, rid, role="assistant")
        await engine.dispose()
        return status, [r.text for r in rows]

    return asyncio.run(body())


CONTINUE = {"kind": "continue", "instruction": "keep going", "text": "On it. Reopening the run."}
OUT_OF_TOKENS = "This run has used its token budget. Start a new run to carry on."


@pytest.mark.parametrize("kwargs", [{}, {"playbooks": ["SQL injection testing"]}, {"queued": True}])
def test_chat_does_not_restart_a_run_with_no_tokens_left(monkeypatch, kwargs):
    calls = _budget_setup(monkeypatch, CONTINUE)
    status, texts = _chat_with_budget("keep going", tokens=160, budget_tokens=100, **kwargs)
    assert status == "stopped"
    assert texts == [OUT_OF_TOKENS]
    assert calls["enqueued"] == [] and calls["steers"] == [] and calls["controls"] == []


def test_a_question_about_a_run_with_no_tokens_left_is_still_answered(monkeypatch):
    calls = _budget_setup(monkeypatch, {"kind": "reply", "text": "Two hosts, no root yet."})
    status, texts = _chat_with_budget("what did you find?", tokens=160, budget_tokens=100)
    assert status == "stopped"
    assert texts == ["Two hosts, no root yet."]
    assert calls["enqueued"] == []


@pytest.mark.parametrize("budget_tokens", [None, 0, 161])
def test_chat_still_restarts_a_run_with_tokens_left(monkeypatch, budget_tokens):
    calls = _budget_setup(monkeypatch, CONTINUE)
    status, texts = _chat_with_budget("keep going", tokens=160, budget_tokens=budget_tokens)
    assert status == "running"
    assert texts == ["On it. Reopening the run."]
    assert calls["enqueued"] == ["run_engagement"] and calls["steers"] == ["keep going"]
