"""Agent rows are closed out on every exit path of LiveRunner.run (issue #401)."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.execution import SimBackend
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import agents as agents_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


@pytest.fixture
def closed(monkeypatch):
    calls: list[tuple[str, str]] = []
    state = {"run_status": "running"}

    @asynccontextmanager
    async def scope():
        yield object()

    async def close_open(_s, rid, status):
        calls.append((rid, status))
        return 1

    async def get_run(_s, _rid):
        return SimpleNamespace(status=state["run_status"])

    monkeypatch.setattr(runner_mod, "session_scope", scope)
    monkeypatch.setattr(runner_mod.agents_repo, "close_open", close_open)
    monkeypatch.setattr(runner_mod.runs_repo, "get", get_run)
    return calls, state


def _runner(monkeypatch, behaviour):
    r = LiveRunner(object(), "run-agents")

    async def fake_run():
        return await behaviour()

    monkeypatch.setattr(r, "_run", fake_run)
    return r


@pytest.mark.asyncio
async def test_completed_run_marks_agents_done(monkeypatch, closed):
    calls, _ = closed

    async def behaviour():
        return "done"

    await _runner(monkeypatch, behaviour).run()
    assert calls == [("run-agents", "done")]


@pytest.mark.asyncio
async def test_stopped_run_marks_agents_idle(monkeypatch, closed):
    calls, _ = closed

    async def behaviour():
        return "idle"

    await _runner(monkeypatch, behaviour).run()
    assert calls == [("run-agents", "idle")]


@pytest.mark.asyncio
async def test_failed_run_marks_agents_failed(monkeypatch, closed):
    calls, _ = closed

    async def behaviour():
        return "failed"

    await _runner(monkeypatch, behaviour).run()
    assert calls == [("run-agents", "failed")]


@pytest.mark.asyncio
async def test_escaping_error_marks_agents_failed_and_still_raises(monkeypatch, closed):
    calls, _ = closed

    async def behaviour():
        raise RuntimeError("load blew up")

    with pytest.raises(RuntimeError, match="load blew up"):
        await _runner(monkeypatch, behaviour).run()
    assert calls == [("run-agents", "failed")]


@pytest.mark.asyncio
async def test_cancelled_run_marks_agents_idle(monkeypatch, closed):
    calls, _ = closed

    async def behaviour():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _runner(monkeypatch, behaviour).run()
    assert calls == [("run-agents", "idle")]


@pytest.mark.asyncio
async def test_cancelled_paused_run_leaves_agents_alone(monkeypatch, closed):
    calls, state = closed
    state["run_status"] = "paused"

    async def behaviour():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _runner(monkeypatch, behaviour).run()
    assert calls == []


@pytest.mark.asyncio
async def test_agent_update_failure_does_not_mask_the_result(monkeypatch, closed):
    async def boom(*_a):
        raise RuntimeError("db down")

    monkeypatch.setattr(runner_mod.agents_repo, "close_open", boom)

    async def ok():
        return "done"

    await _runner(monkeypatch, ok).run()

    async def fails():
        raise ValueError("real error")

    with pytest.raises(ValueError, match="real error"):
        await _runner(monkeypatch, fails).run()


class FinishFirstLLM:
    async def complete(self, messages, tools=None, tool_choice="auto"):
        return {"role": "assistant", "content": "",
                "tool_calls": [{"id": "c_finish", "name": "finish",
                                "arguments": '{"summary": "nothing to do"}'}]}


class BrokenBackend(SimBackend):
    async def start(self, on_status=None):
        raise RuntimeError("docker is down")


async def _seed(name):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Recon", "model": "kimi-k3"})
    return ses.id, run.id


async def _cleanup(sid, rid):
    from redcell_core.models import Agent, AgentEdge
    from redcell_core.models import Run as _Run
    from redcell_core.models import Session as _Session
    from sqlalchemy import delete
    async with session_scope() as s:
        for m in (Agent, AgentEdge):
            await s.execute(delete(m).where(m.run_id == rid))
        await s.execute(delete(_Run).where(_Run.session_id == sid))
        await s.execute(delete(_Session).where(_Session.id == sid))


async def _run_live(rid, backend):
    from redcell_core.config import settings as _s
    _s.checkpoint_enabled = False
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, rid)
    runner.llm = FinishFirstLLM()
    runner.backend = backend
    await asyncio.wait_for(runner.run(), timeout=30)


@pytest.mark.asyncio
async def test_completed_run_closes_orchestrator_and_stale_executors():
    sid, rid = await _seed("AgentStatusDone")
    try:
        async with session_scope() as s:
            root = await agents_repo.add(s, {"run_id": rid, "name": "orchestrator", "role": "root",
                                             "status": "done", "action": "", "calls": 0})
            stale = await agents_repo.add(s, {"run_id": rid, "name": "recon", "role": "executor",
                                              "status": "running", "parent_id": root.id,
                                              "action": "", "calls": 0})
            finished = await agents_repo.add(s, {"run_id": rid, "name": "web", "role": "executor",
                                                 "status": "done", "parent_id": root.id,
                                                 "action": "", "calls": 0})
        await _run_live(rid, SimBackend())
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
            nodes = {a.id: a.status for a in (await agents_repo.graph(s, rid))[0]}
        assert run.status == "completed"
        assert nodes == {root.id: "done", stale.id: "idle", finished.id: "done"}
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_resumed_then_failed_run_marks_orchestrator_failed():
    sid, rid = await _seed("AgentStatusFailed")
    try:
        async with session_scope() as s:
            await agents_repo.add(s, {"run_id": rid, "name": "orchestrator", "role": "root",
                                      "status": "idle", "action": "", "calls": 0})
        await _run_live(rid, BrokenBackend())
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
            nodes, _ = await agents_repo.graph(s, rid)
        assert run.status == "failed"
        assert [(a.role, a.status) for a in nodes] == [("root", "failed")]
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_close_open_skips_other_runs_and_finished_rows():
    sid, rid = await _seed("AgentStatusRepo")
    sid2, rid2 = await _seed("AgentStatusRepoOther")
    try:
        async with session_scope() as s:
            waiting = await agents_repo.add(s, {"run_id": rid, "name": "a", "role": "executor",
                                                "status": "waiting", "action": "", "calls": 0})
            failed = await agents_repo.add(s, {"run_id": rid, "name": "b", "role": "executor",
                                               "status": "failed", "action": "", "calls": 0})
            other = await agents_repo.add(s, {"run_id": rid2, "name": "c", "role": "executor",
                                              "status": "running", "action": "", "calls": 0})
            assert await agents_repo.close_open(s, rid, "idle") == 1
        async with session_scope() as s:
            assert (await agents_repo.get(s, waiting.id)).status == "idle"
            assert (await agents_repo.get(s, failed.id)).status == "failed"
            assert (await agents_repo.get(s, other.id)).status == "running"
    finally:
        await _cleanup(sid, rid)
        await _cleanup(sid2, rid2)
