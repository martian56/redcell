import json

import pytest
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.reporting import generate as generate_mod
from redcell_core.engine.reporting.generate import cut_short_runs
from redcell_core.models import File, Report
from redcell_core.repositories import notifications as notifications_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import runs as runs_repo
from sqlalchemy import delete
from test_objective_mode import ScriptLLM, _call, _cleanup, _drive, _msg, _session_run

PLAN = [{"title": "Map the shop API", "status": "done"},
        {"title": "Test the login form", "status": "in_progress"},
        {"title": "Check the admin area", "status": "pending"}]


class MeteredLLM(ScriptLLM):
    async def complete(self, messages, tools=None, tool_choice="auto"):
        return {**await super().complete(messages, tools, tool_choice), "usage_tokens": 60}


async def _set(rid, **values):
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        for key, value in values.items():
            setattr(run, key, value)


def _assistant(chat):
    return [m.text for m in chat if m.role == "assistant"]


@pytest.mark.asyncio
async def test_a_run_out_of_tokens_is_stopped_and_says_what_was_not_done(monkeypatch):
    sent = []

    async def notify(s, **kw):
        sent.append(kw)

    monkeypatch.setattr(notifications_repo, "notify", notify)
    sid, rid = await _session_run("Run a full assessment of the shop.")
    await _set(rid, budget_tokens=100)
    llm = MeteredLLM([
        _msg(_call("decide_objective", objective_driven=False)),
        _msg(_call("update_plan", "c1", tasks=PLAN)),
    ])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "stopped"
        assert run.phase == "Reconnaissance"
        assert run.failure_reason == ("Stopped at the budget limit: the token budget ran out (100 tokens), "
                                      "2 plan items not done")
        last = _assistant(chat)[-1]
        assert last.startswith(run.failure_reason + ".")
        assert "- Test the login form" in last and "- Check the admin area" in last
        assert "Map the shop API" not in last
        [note] = [n for n in sent if n["kind"] == "run_completed"]
        assert note["title"] == "Run stopped at the budget limit"
        async with session_scope() as s:
            rows = await runs_repo.list_for_session(s, sid)
        assert cut_short_runs(rows) == [{
            "runId": rid, "name": "r", "reason": run.failure_reason,
            "notDone": ["Test the login form", "Check the admin area"]}]
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_a_run_at_the_step_limit_is_stopped(monkeypatch):
    monkeypatch.setattr(runner_mod, "MAX_ORCH_STEPS", 1)
    sid, rid = await _session_run("Run a full assessment of the shop.")
    llm = ScriptLLM([
        _msg(_call("decide_objective", objective_driven=False)),
        _msg(_call("update_plan", "c1", tasks=PLAN[1:2])),
    ])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "stopped"
        assert run.failure_reason == ("Stopped at the budget limit: the orchestrator reached its 1-step limit, "
                                      "1 plan item not done")
        assert "Send a message to continue this run" in _assistant(chat)[-1]
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_a_run_that_finishes_on_its_last_tokens_is_completed():
    sid, rid = await _session_run("Run a full assessment of the shop.")
    await _set(rid, budget_tokens=100, failure_reason="Stopped at the budget limit: earlier")
    llm = MeteredLLM([
        _msg(_call("decide_objective", objective_driven=False)),
        _msg(_call("finish", "c1", summary="Assessment done.")),
    ])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "completed"
        assert run.failure_reason is None
        assert _assistant(chat) == ["Assessment done."]
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_a_met_objective_past_the_budget_is_completed():
    sid, rid = await _session_run("Capture the flag.")
    await _set(rid, budget_tokens=100, tokens=150, planner={"objective": {
        "mode": "objective", "text": "Capture the flag.", "source": "model", "met": True,
        "result": "FLAG{x}", "steps": ["a"], "delivered": False, "closed": False}})
    try:
        run, _ = await _drive(rid, ScriptLLM([]))
        assert run.status == "completed" and run.failure_reason is None
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_the_generated_report_lists_only_runs_cut_short(monkeypatch):
    stored = []

    async def put(bucket, key, data, content_type):
        stored.append(json.loads(data))

    monkeypatch.setattr(generate_mod.storage, "put", put)
    sid, rid = await _session_run("Run a full assessment of the shop.")
    async with session_scope() as s:
        await runs_repo.set_plan(s, rid, PLAN[1:])
        await runs_repo.set_cut_short(s, rid, "Stopped at the budget limit: x")
        await runs_repo.create(s, {"session_id": sid, "name": "by hand", "status": "stopped", "model": "m"})
        report = await reports_repo.create(s, sid, "T", ["json"])
    try:
        await generate_mod.generate_report(report.id)
        assert stored[0]["cutShortRuns"] == [{
            "runId": rid, "name": "r", "reason": "Stopped at the budget limit: x",
            "notDone": ["Test the login form", "Check the admin area"]}]
    finally:
        async with session_scope() as s:
            await s.execute(delete(File).where(File.session_id == sid))
            await s.execute(delete(Report).where(Report.id == report.id))
        await _cleanup(sid)
