"""Playbooks the operator attaches to a message reach the next delegation as forced picks."""

import asyncio

import pytest
from redcell_core import steer
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import skills as skills_repo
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


@pytest.mark.asyncio
async def test_attached_playbooks_are_forced_on_the_next_delegations_only():
    r = await _runner()
    assert await r._queue_operator_playbooks([SQLI]) == [SQLI]

    first = r._launch_executor("executor", "map the open ports")
    second = r._launch_executor("executor", "check the banner", skills=[UPLOAD])
    await _settle(r)
    assert first["playbooks"][0] == SQLI
    assert second["playbooks"][:2] == [SQLI, UPLOAD]
    assert r._launched[0][0] == SQLI

    r._settle_operator_playbooks()
    third = r._launch_executor("executor", "map the open ports")
    await _settle(r)
    assert SQLI not in third.get("playbooks", [])


@pytest.mark.asyncio
async def test_pending_playbooks_wait_for_a_delegation():
    r = await _runner()
    await r._queue_operator_playbooks([SQLI])
    r._settle_operator_playbooks()
    out = r._launch_executor("executor", "map the open ports")
    await _settle(r)
    assert out["playbooks"][0] == SQLI


@pytest.mark.asyncio
async def test_unknown_or_empty_attachments_are_ignored():
    r = await _runner()
    assert await r._queue_operator_playbooks(None) == []
    assert await r._queue_operator_playbooks(["  "]) == []
    await r._queue_operator_playbooks(["Not a playbook"])
    out = r._launch_executor("executor", "map the open ports")
    await _settle(r)
    assert out["unknown_skills"] == ["Not a playbook"]


@pytest.mark.asyncio
async def test_plan_step_tells_the_orchestrator_and_queues_the_playbooks(monkeypatch):
    r = await _runner()
    seen: list[list[dict]] = []

    async def fake_drain(run_id):
        return [{"text": "test the login form", "attachments": [], "priority": False,
                 "playbooks": [SQLI]}]

    async def fake_complete(messages, tools):
        seen.append(messages)
        return {"role": "assistant", "content": "ok", "tool_calls": []}

    async def no_nudge():
        return None

    async def quiet_event(*args, **kwargs):
        return None

    monkeypatch.setattr(steer, "drain_steer", fake_drain)
    r._event = quiet_event
    r._complete = fake_complete
    r._stall_nudge = no_nudge
    await r._plan({"messages": [], "steps": 0})
    operator = [m["content"] for m in seen[0] if "[Operator message]" in str(m.get("content"))]
    assert operator and SQLI in operator[0]
    assert r._operator_playbooks == [SQLI]


@pytest.mark.asyncio
async def test_steer_round_trip_keeps_playbooks():
    r = await _runner()
    await steer.drain_steer(r.run_id)
    await steer.push_steer(r.run_id, "go", playbooks=[SQLI])
    drained = await steer.drain_steer(r.run_id)
    assert drained and drained[0]["playbooks"] == [SQLI]


class _BrokenRedis:
    async def rpush(self, *args, **kwargs):
        raise ConnectionError("redis is down")


@pytest.mark.asyncio
async def test_push_steer_reports_when_redis_drops_the_directive(monkeypatch):
    monkeypatch.setattr(steer, "_r", _BrokenRedis())
    assert await steer.push_steer("run-x", "go") is False
