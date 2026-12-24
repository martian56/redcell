import asyncio

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import agents as agents_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.schemas import Agent as AgentSchema


async def _seed(name):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Recon", "model": "kimi-k3"})
        root = await agents_repo.add(s, {"run_id": run.id, "name": "orchestrator", "role": "root",
                                         "status": "running", "action": "", "calls": 0})
    return ses.id, run.id, root.id


async def _cleanup(sid, rid):
    from redcell_core.models import Agent, AgentEdge, Run, Session, Shell
    from sqlalchemy import delete
    async with session_scope() as s:
        for m in (Agent, AgentEdge):
            await s.execute(delete(m).where(m.run_id == rid))
        await s.execute(delete(Shell).where(Shell.session_id == sid))
        await s.execute(delete(Run).where(Run.session_id == sid))
        await s.execute(delete(Session).where(Session.id == sid))


async def _runner(monkeypatch, sid, rid, root_id):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    r = LiveRunner(bus, rid)
    r.session_id = sid
    r.orch_id = root_id

    async def nothing(*a, **k):
        return None

    async def preamble(*a, **k):
        return [{"role": "user", "content": "go"}]

    async def not_stopped():
        return False

    for name in ("_event", "_gate", "_decision_open", "_decision_close"):
        monkeypatch.setattr(r, name, nothing)
    monkeypatch.setattr(r, "_executor_preamble", preamble)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    return r


async def _executor(rid):
    async with session_scope() as s:
        nodes, _ = await agents_repo.graph(s, rid)
    return next(a for a in nodes if a.role == "executor")


def _call(name, cid, arguments):
    return {"id": cid, "name": name, "arguments": arguments}


@pytest.mark.asyncio
async def test_an_executor_records_its_objective_times_findings_and_outcome(monkeypatch):
    sid, rid, root = await _seed("TimelineDone")
    try:
        r = await _runner(monkeypatch, sid, rid, root)
        while_running = []

        async def record(args):
            title = args["title"]
            if title == "Repeat":
                return {"id": "RC-1", "recorded": True, "merged": True, "merged_into": "RC-1"}
            if title == "Rollup":
                return {"recorded": False, "rollup": True, "covered_by": ["RC-1"]}
            return {"id": f"RC-{title}", "recorded": True}

        replies = [
            {"tool_calls": [_call("record_finding", "c1", '{"title": "1"}'),
                            _call("record_finding", "c2", '{"title": "Repeat"}'),
                            _call("record_finding", "c3", '{"title": "Rollup"}')]},
            {"tool_calls": [_call("report", "c4", '{"summary": "two\\nholes", "finding": {"title": "2"}}')]},
        ]

        async def complete(messages, tools, source="orchestrator"):
            while_running.append(await _executor(rid))
            return replies.pop(0)

        monkeypatch.setattr(r, "_record_finding", record)
        monkeypatch.setattr(r, "_complete", complete)
        await r._delegate("web", "Test the search box for injection", objective_id="t2")

        first, second = while_running
        assert first.status == "running"
        assert first.objective == "Test the search box for injection"
        assert first.objective_id == "t2"
        assert first.started_at and first.finished_at is None and first.outcome is None
        assert (first.findings_count, second.findings_count) == (0, 1)

        done = await _executor(rid)
        assert done.status == "done"
        assert done.finished_at >= done.started_at == first.started_at
        assert done.outcome == "two holes"
        assert done.findings_count == 2
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_an_executor_that_raises_is_failed_with_the_reason(monkeypatch):
    sid, rid, root = await _seed("TimelineFailed")
    try:
        r = await _runner(monkeypatch, sid, rid, root)

        async def complete(messages, tools, source="orchestrator"):
            raise RuntimeError("model gateway timed out")

        monkeypatch.setattr(r, "_complete", complete)
        with pytest.raises(RuntimeError):
            await r._delegate("web", "probe")
        row = await _executor(rid)
        assert (row.status, row.outcome) == ("failed", "model gateway timed out")
        assert row.finished_at
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_a_cancelled_executor_is_stopped_not_done(monkeypatch):
    sid, rid, root = await _seed("TimelineCancelled")
    try:
        r = await _runner(monkeypatch, sid, rid, root)
        waiting = asyncio.Event()

        async def complete(messages, tools, source="orchestrator"):
            waiting.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(r, "_complete", complete)
        task = asyncio.create_task(r._delegate("web", "probe"))
        await asyncio.wait_for(waiting.wait(), timeout=10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        row = await _executor(rid)
        assert (row.status, row.outcome) == ("idle", "Stopped before it finished")
        assert row.finished_at
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_closing_a_run_stamps_open_agents_and_a_resume_clears_the_orchestrator():
    sid, rid, root = await _seed("TimelineClose")
    try:
        async with session_scope() as s:
            done = await agents_repo.add(s, {"run_id": rid, "name": "a", "role": "executor", "status": "done",
                                             "action": "", "calls": 0, "outcome": "mapped",
                                             "finished_at": "2026-12-01T00:00:00+00:00"})
            assert await agents_repo.close_open(s, rid, "failed") == 1
        async with session_scope() as s:
            closed = await agents_repo.get(s, root)
            assert closed.status == "failed" and closed.finished_at
            assert closed.outcome == "The run failed"
            kept = await agents_repo.get(s, done.id)
            assert (kept.outcome, kept.finished_at) == ("mapped", "2026-12-01T00:00:00+00:00")
        async with session_scope() as s:
            assert await LiveRunner(object(), rid)._ensure_orchestrator(s) == root
        async with session_scope() as s:
            resumed = await agents_repo.get(s, root)
            assert (resumed.status, resumed.finished_at, resumed.outcome) == ("running", None, None)
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_a_delegation_keeps_only_a_task_id_that_is_in_the_plan(monkeypatch):
    r = LiveRunner(object(), "run-task-id")
    r._plan_tasks = [{"id": "t1", "title": "map", "status": "in_progress", "note": ""}]
    r._playbooks = []
    seen = []

    async def run_executor(agent_name, objective, budget, skills, llm=None, objective_id=None):
        seen.append(objective_id)

    monkeypatch.setattr(r, "_run_executor", run_executor)
    for task_id in ("t1", "t9", None):
        r._launch_executor("web", "probe", task_id=task_id)
        await asyncio.gather(*r._executor_tasks)
        await asyncio.sleep(0)
    assert seen == ["t1", None, None]


def test_a_row_from_before_the_new_fields_still_serialises():
    from redcell_core.models import Agent
    row = Agent(id="ag-old", run_id="run-old", name="recon", role="executor", status="done",
                action="mapped 3 hosts", calls=4)
    out = AgentSchema.model_validate(row).model_dump(by_alias=True)
    assert out["name"] == "recon" and out["calls"] == 4
    for key in ("objectiveId", "objective", "startedAt", "finishedAt", "outcome", "findingsCount"):
        assert out[key] is None
