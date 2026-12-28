"""Playbooks the operator attaches to a message reach the next delegation as forced picks."""

import asyncio
import json

import pytest
from redcell_core import steer
from redcell_core.bus import chat_channel
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import skills as skills_repo
from redcell_core.signing import signed
from redcell_core.skills import clear_cache

SQLI = "SQL injection testing"
UPLOAD = "File upload and path traversal"


async def _runner() -> LiveRunner:
    clear_cache()
    async with session_scope() as s:
        await skills_repo.delete_row(s, SQLI)
        await skills_repo.delete_row(s, UPLOAD)
        ses = await sessions_repo.create(s, {"name": "OperatorPlaybooks", "client": "C", "kind": "general",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
    r = LiveRunner(object(), run.id)
    r.llm = object()
    r.backend = object()
    await r._load()
    launched: list[list[str]] = []

    async def fake_run_executor(agent_name, objective, budget, skills, llm=None):
        launched.append([k.name for k in skills])

    r._run_executor = fake_run_executor
    r._launched = launched
    return r


async def _settle(r: LiveRunner) -> None:
    await asyncio.gather(*list(r._executor_tasks))


class _ChatBus:
    def __init__(self, answers: list[dict]):
        self.answers = answers

    async def publish_json(self, channel, payload):
        return None

    async def subscribe(self, channel):
        for answer in self.answers:
            yield json.dumps(answer)


def _call(idx: int, name: str, **args) -> dict:
    return {"id": f"call-{idx}", "name": name, "arguments": json.dumps(args)}


def _turn(*calls: dict) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": list(calls)}


def _plan_hooks(monkeypatch, r: LiveRunner, directives: list[dict]) -> list[list[dict]]:
    seen: list[list[dict]] = []

    async def fake_drain(run_id):
        out = list(directives)
        directives.clear()
        return out

    async def fake_complete(messages, tools):
        seen.append(messages)
        return {"role": "assistant", "content": "ok", "tool_calls": []}

    async def no_nudge():
        return None

    async def quiet_event(*args, **kwargs):
        return None

    monkeypatch.setattr(steer, "read_steer", fake_drain)
    r._event = quiet_event
    r._complete = fake_complete
    r._stall_nudge = no_nudge
    return seen


@pytest.mark.asyncio
async def test_launch_forces_the_operator_playbooks_first():
    r = await _runner()
    first = r._launch_executor("executor", "map the open ports", operator_playbooks=[SQLI])
    second = r._launch_executor("executor", "check the banner", skills=[UPLOAD], operator_playbooks=[SQLI])
    plain = r._launch_executor("executor", "map the open ports")
    await _settle(r)
    assert first["playbooks"][0] == SQLI
    assert second["playbooks"][:2] == [SQLI, UPLOAD]
    assert r._launched[0][0] == SQLI
    assert SQLI not in plain.get("playbooks", [])


@pytest.mark.asyncio
async def test_unknown_or_empty_attachments_are_ignored():
    r = await _runner()
    assert await r._accept_operator_playbooks(None) == []
    assert await r._accept_operator_playbooks(["  "]) == []
    assert await r._accept_operator_playbooks([SQLI, "sql injection testing"]) == [SQLI]
    out = r._launch_executor("executor", "map the open ports", operator_playbooks=["Not a playbook"])
    await _settle(r)
    assert out["unknown_skills"] == ["Not a playbook"]


@pytest.mark.asyncio
async def test_plan_tells_the_orchestrator_and_keeps_the_playbooks_in_state(monkeypatch):
    r = await _runner()
    seen = _plan_hooks(monkeypatch, r, [{"text": "test the login form", "attachments": [],
                                         "priority": False, "playbooks": [SQLI]}])
    state = await r._plan({"messages": [], "steps": 0})
    operator = [m["content"] for m in seen[0] if "[Operator message]" in str(m.get("content"))]
    assert operator and SQLI in operator[0]
    assert state["operator_playbooks"] == [SQLI]


@pytest.mark.asyncio
async def test_playbooks_wait_in_state_until_a_delegation_carries_them():
    r = await _runner()
    waiting = await r._act({"messages": [], "operator_playbooks": [SQLI],
                            "pending": _turn(_call(0, "list_skills"))})
    assert waiting["operator_playbooks"] == [SQLI]
    carried = await r._act({**waiting, "pending": _turn(
        _call(1, "delegate", agent="executor", objective="map the open ports"),
        _call(2, "delegate", agent="executor", objective="check the banner"),
    )})
    await _settle(r)
    assert [names[0] for names in r._launched] == [SQLI, SQLI]
    assert carried["operator_playbooks"] == []


@pytest.mark.asyncio
async def test_a_restarted_runner_still_applies_the_playbooks_from_state(monkeypatch):
    first = await _runner()
    _plan_hooks(monkeypatch, first, [{"text": "go", "attachments": [], "priority": False,
                                      "playbooks": [SQLI]}])
    state = await first._plan({"messages": [], "steps": 0})

    restarted = LiveRunner(object(), first.run_id)
    restarted.llm = object()
    restarted.backend = object()
    await restarted._load()
    launched: list[list[str]] = []

    async def fake_run_executor(agent_name, objective, budget, skills, llm=None):
        launched.append([k.name for k in skills])

    restarted._run_executor = fake_run_executor
    after = await restarted._act({**state, "pending": _turn(
        _call(0, "delegate", agent="executor", objective="map the open ports"))})
    await _settle(restarted)
    assert launched and launched[0][0] == SQLI
    assert after["operator_playbooks"] == []


@pytest.mark.asyncio
async def test_an_answer_with_new_playbooks_does_not_rearm_carried_ones(monkeypatch):
    r = await _runner()
    r.bus = _ChatBus([signed(chat_channel(r.run_id), {
        "role": "operator", "text": "use uploads too", "playbooks": [UPLOAD]})])
    after = await r._act({"messages": [], "operator_playbooks": [SQLI], "pending": _turn(
        _call(0, "delegate", agent="executor", objective="map the open ports"),
        _call(1, "ask_operator", question="Anything else?"),
    )})
    await _settle(r)
    assert r._launched[0][0] == SQLI
    assert after["operator_playbooks"] == [UPLOAD]
    reply = json.loads(after["messages"][-1]["content"])["operator_reply"]
    assert UPLOAD in reply

    _plan_hooks(monkeypatch, r, [])
    planned = await r._plan({**after, "steps": 0})
    assert planned["operator_playbooks"] == [UPLOAD]
    final = await r._act({**planned, "pending": _turn(
        _call(2, "delegate", agent="executor", objective="check the banner"))})
    await _settle(r)
    assert r._launched[-1][0] == UPLOAD
    assert SQLI not in r._launched[-1][:1]
    assert final["operator_playbooks"] == []


@pytest.mark.asyncio
async def test_steer_round_trip_keeps_playbooks():
    r = await _runner()
    await steer.read_steer(r.run_id)
    await steer.push_steer(r.run_id, "go", playbooks=[SQLI])
    queued = await steer.read_steer(r.run_id)
    assert queued and queued[-1]["playbooks"] == [SQLI]
    await steer.ack_steer(r.run_id, [d["id"] for d in queued])
    assert await steer.read_steer(r.run_id) == []


class _BrokenRedis:
    async def rpush(self, *args, **kwargs):
        raise ConnectionError("redis is down")


@pytest.mark.asyncio
async def test_push_steer_reports_when_redis_drops_the_directive(monkeypatch):
    monkeypatch.setattr(steer, "_r", _BrokenRedis())
    assert await steer.push_steer("run-x", "go") is False
