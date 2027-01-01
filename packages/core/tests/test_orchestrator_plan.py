"""The orchestrator keeps a task plan: update_plan validates and stores it, finish
waits once for open tasks, a stalled loop is nudged once, each plan step sees the
plan, and the next run in the session starts from the previous plan."""

import json

import pytest
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.run import plan as plan_mod
from redcell_core.engine.runner import MAX_ORCH_STEPS, LiveRunner
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


class _FakeBus:
    def __init__(self):
        self.published = []

    async def publish_json(self, channel, payload):
        self.published.append((channel, payload))


async def _session_with_run(name: str, started_at: str = "2026-12-01T00:00:00Z"):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": started_at})
        return ses.id, run.id


async def _add_run(sid: str, started_at: str) -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "r2", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": started_at})
        return run.id


def test_normalize_assigns_ids_trims_and_caps():
    tasks, err = plan_mod.normalize_plan([
        {"title": "  map the web app  ", "status": "in_progress"},
        {"id": "t2", "title": "test login", "status": "pending", "note": "x" * 900},
        {"title": "t" * 300},
        {"title": "fuzz api", "status": "DONE"},
    ])
    assert err is None
    assert [t["id"] for t in tasks] == ["t1", "t2", "t3", "t4"]
    assert tasks[0]["title"] == "map the web app"
    assert len(tasks[1]["note"]) == plan_mod.NOTE_MAX
    assert len(tasks[2]["title"]) == plan_mod.TITLE_MAX
    assert tasks[2]["status"] == "pending"
    assert tasks[3]["status"] == "done"
    assert all(set(t) == {"id", "title", "status", "note"} for t in tasks)


def test_normalize_skips_ids_already_taken():
    tasks, err = plan_mod.normalize_plan([{"title": "a"}, {"id": "t1", "title": "b"}])
    assert err is None
    assert [t["id"] for t in tasks] == ["t2", "t1"]


def test_normalize_allows_several_in_progress():
    tasks, err = plan_mod.normalize_plan([{"title": "a", "status": "in_progress"},
                                          {"title": "b", "status": "in_progress"}])
    assert err is None and len(tasks) == 2


@pytest.mark.parametrize("raw, fragment", [
    ("not a list", "must be a list"),
    ([{"title": "a", "status": "blocked"}], "unknown status 'blocked'"),
    ([{"title": "   "}], "needs a title"),
    (["just text"], "must be an object"),
    ([{"id": "x", "title": "a"}, {"id": "x", "title": "b"}], "more than once"),
    ([{"title": f"task {i}"} for i in range(31)], "at most 30"),
])
def test_normalize_rejects_bad_input(raw, fragment):
    tasks, err = plan_mod.normalize_plan(raw)
    assert tasks == []
    assert fragment in err


def test_render_plan_is_one_line_per_task():
    text = plan_mod.render_plan([
        {"id": "t1", "title": "map hosts", "status": "done", "note": "3 hosts"},
        {"id": "t2", "title": "test smb", "status": "pending", "note": ""},
    ])
    assert text.splitlines() == ["[done] t1: map hosts (3 hosts)", "[pending] t2: test smb"]


def test_plan_context_when_empty_and_filled():
    assert "No plan yet" in plan_mod.plan_context([])
    filled = plan_mod.plan_context([{"id": "t1", "title": "a", "status": "pending", "note": ""}])
    assert filled.splitlines() == ["[Current plan]", "[pending] t1: a"]


def test_carry_over_text():
    assert plan_mod.carry_over_text([], None) is None
    assert plan_mod.carry_over_text(None, "   ") is None
    text = plan_mod.carry_over_text(
        [{"id": "t1", "title": "exploit sqli", "status": "dropped", "note": "patched"}],
        "y" * 2000,
    )
    assert "[dropped] t1: exploit sqli (patched)" in text
    assert "y" * plan_mod.CLOSING_MAX in text and "y" * (plan_mod.CLOSING_MAX + 1) not in text
    only_closing = plan_mod.carry_over_text([], "Found an open redis.")
    assert "final plan" not in only_closing and "Found an open redis." in only_closing
    assert "\u2014" not in text


def test_task_plan_prompt_is_in_every_kind():
    from redcell_core.engine.kinds import get_kind
    from redcell_core.engine.kinds.base import TASK_PLAN, OrchestratorContext

    ctx = OrchestratorContext(goal="g", scope=["*.t"], targets=["https://t"])
    for kind in ("general", "network", "code", "osint", "mobile"):
        assert TASK_PLAN in get_kind(kind).orchestrator_system(ctx)
    assert "\u2014" not in TASK_PLAN


@pytest.mark.asyncio
async def test_update_plan_persists_and_publishes():
    sid, rid = await _session_with_run("PlanStore")
    bus = _FakeBus()
    r = LiveRunner(bus, rid)
    res = await r._dispatch("update_plan", {"tasks": [
        {"title": "map hosts", "status": "in_progress"},
        {"title": "test smb", "status": "pending"},
    ]})
    assert res == {"ok": True, "tasks": 2, "open": 2}
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
    assert [t["id"] for t in run.plan] == ["t1", "t2"]
    assert r._plan_tasks == run.plan
    events = [p for _, p in bus.published if p.get("type") == "plan"]
    assert len(events) == 1
    assert json.loads(events[0]["text"]) == run.plan


@pytest.mark.asyncio
async def test_update_plan_error_does_not_store():
    sid, rid = await _session_with_run("PlanBad")
    bus = _FakeBus()
    r = LiveRunner(bus, rid)
    res = await r._update_plan({"tasks": [{"title": "a", "status": "maybe"}]})
    assert "unknown status" in res["error"]
    assert bus.published == []
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
    assert run.plan == []


def _finish_ready(monkeypatch, r):
    async def no_block(name, args, agent_id=None):
        return None

    async def idle():
        return {"executor_reports": []}

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(r, "_intercept_tool", no_block)
    monkeypatch.setattr(r, "_await_executors", idle)
    monkeypatch.setattr(r, "_event", noop)


@pytest.mark.asyncio
async def test_finish_waits_once_for_open_tasks(monkeypatch):
    r = LiveRunner(object(), "run-plan-finish")
    _finish_ready(monkeypatch, r)
    r._plan_tasks = [{"id": "t1", "title": "a", "status": "done", "note": ""},
                     {"id": "t2", "title": "b", "status": "pending", "note": ""}]
    first = await r._dispatch("finish", {"summary": "s"})
    assert first["finish_deferred"] is True
    assert first["open_tasks"] == "[pending] t2: b"
    second = await r._dispatch("finish", {"summary": "s"})
    assert second == {"ok": True}


@pytest.mark.asyncio
async def test_finish_goes_through_when_plan_is_closed(monkeypatch):
    r = LiveRunner(object(), "run-plan-closed")
    _finish_ready(monkeypatch, r)
    r._plan_tasks = [{"id": "t1", "title": "a", "status": "dropped", "note": "n/a"}]
    assert await r._dispatch("finish", {"summary": "s"}) == {"ok": True}


@pytest.mark.asyncio
async def test_act_keeps_running_when_finish_is_deferred(monkeypatch):
    r = LiveRunner(object(), "run-plan-act")
    _finish_ready(monkeypatch, r)

    async def fake_open(*a, **k):
        return None

    async def fake_close(*a, **k):
        return None

    monkeypatch.setattr(r, "_decision_open", fake_open)
    monkeypatch.setattr(r, "_decision_close", fake_close)
    r._plan_tasks = [{"id": "t1", "title": "a", "status": "in_progress", "note": ""}]
    pending = {"tool_calls": [{"id": "c1", "name": "finish", "arguments": "{}"}]}
    out = await r._act({"messages": [], "pending": pending})
    assert not out["done"]
    assert "finish_deferred" in out["messages"][-1]["content"]
    out = await r._act({"messages": [], "pending": pending})
    assert out["done"] is True


@pytest.mark.asyncio
async def test_stall_nudge_fires_once_after_twelve_quiet_steps(monkeypatch):
    r = LiveRunner(object(), "run-plan-stall")
    findings = {"n": 0}

    async def total():
        return findings["n"]

    monkeypatch.setattr(r, "_finding_total", total)
    assert await r._stall_nudge() is None
    for _ in range(plan_mod.STALL_STEPS - 1):
        assert await r._stall_nudge() is None
    findings["n"] = 1
    assert await r._stall_nudge() is None
    for _ in range(plan_mod.STALL_STEPS - 1):
        assert await r._stall_nudge() is None
    assert await r._stall_nudge() == plan_mod.STALL_NUDGE
    for _ in range(plan_mod.STALL_STEPS * 2):
        assert await r._stall_nudge() is None


@pytest.mark.asyncio
async def test_stall_counter_resets_on_plan_change(monkeypatch):
    r = LiveRunner(object(), "run-plan-reset")

    async def total():
        return 0

    monkeypatch.setattr(r, "_finding_total", total)
    for _ in range(plan_mod.STALL_STEPS):
        assert await r._stall_nudge() is None
    r._plan_rev += 1
    assert await r._stall_nudge() is None
    assert r._stall_steps == 0


@pytest.mark.asyncio
async def test_plan_step_shows_the_plan_and_the_nudge(monkeypatch):
    r = LiveRunner(object(), "run-plan-step")

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def no_directives(run_id):
        return []

    async def nudge():
        return plan_mod.STALL_NUDGE

    captured = {}

    async def fake_complete(messages, tools):
        captured["messages"] = messages
        captured["tools"] = [t["function"]["name"] for t in tools]
        return {"content": "", "tool_calls": []}

    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_event", noop)
    monkeypatch.setattr(r, "_complete", fake_complete)
    monkeypatch.setattr(r, "_stall_nudge", nudge)
    monkeypatch.setattr(runner_mod.steer, "read_steer", no_directives)
    r._plan_tasks = [{"id": "t1", "title": "map hosts", "status": "in_progress", "note": ""}]

    out = await r._plan({"messages": [], "steps": 0})
    sent = [m["content"] for m in captured["messages"]]
    assert sent[-1] == "[Current plan]\n[in_progress] t1: map hosts"
    assert plan_mod.STALL_NUDGE in sent
    assert "update_plan" in captured["tools"]
    stored = [m["content"] for m in out["messages"]]
    assert plan_mod.STALL_NUDGE in stored
    assert not any(c.startswith("[Current plan]") for c in stored)


def test_step_ceiling_is_one_hundred():
    assert MAX_ORCH_STEPS == 100


@pytest.mark.asyncio
async def test_load_restores_the_stored_plan():
    sid, rid = await _session_with_run("PlanLoad")
    async with session_scope() as s:
        await runs_repo.set_plan(s, rid, [{"id": "t1", "title": "a", "status": "pending", "note": ""}])
    r = LiveRunner(object(), rid)
    r.llm = object()
    r.backend = object()
    await r._load()
    assert r._plan_tasks == [{"id": "t1", "title": "a", "status": "pending", "note": ""}]


@pytest.mark.asyncio
async def test_previous_run_context_carries_plan_and_closing_message():
    sid, first = await _session_with_run("PlanCarry", "2026-12-01T00:00:00Z")
    async with session_scope() as s:
        await runs_repo.set_plan(s, first, [
            {"id": "t1", "title": "map hosts", "status": "done", "note": ""},
            {"id": "t2", "title": "crack hashes", "status": "pending", "note": "wordlist too small"},
        ])
        await chat_repo.create(s, first, "assistant", "Starting recon.")
        await chat_repo.create(s, first, "operator", "thanks")
        last = await chat_repo.create(s, first, "assistant", "Done. Two hashes left to crack.")
        last.ts = "9999-01-01T00:00:00Z"
    second = await _add_run(sid, "2026-12-02T00:00:00Z")

    text = await LiveRunner(object(), second)._previous_run_context()
    assert "[pending] t2: crack hashes (wordlist too small)" in text
    assert "Done. Two hashes left to crack." in text
    assert "Starting recon." not in text
    assert await LiveRunner(object(), first)._previous_run_context() is None


@pytest.mark.asyncio
async def test_previous_run_context_none_for_unknown_run():
    assert await LiveRunner(object(), "run-plan-missing")._previous_run_context() is None


@pytest.mark.parametrize(("statuses", "rest"), [
    ([], "no task plan was written"),
    (["done", "pending"], "1 plan item not done"),
    (["done", "pending", "in_progress"], "2 plan items not done"),
])
def test_cut_short_note_counts_the_open_tasks(statuses, rest):
    tasks = [{"title": status, "status": status} for status in statuses]
    note = plan_mod.cut_short_note("the token budget ran out", tasks)
    assert note == f"Stopped at the budget limit: the token budget ran out, {rest}"


def test_cut_short_message_lists_only_the_open_tasks():
    tasks = [{"title": "Scan", "status": "done"}, {"title": "Login", "status": "pending"},
             {"title": "Report", "status": "in_progress"}]
    assert plan_mod.cut_short_message("N", tasks, can_continue=True).splitlines() == [
        "N.", "Not done:", "- Login", "- Report", "Send a message to continue this run, or start a new run."]


def test_cut_short_message_of_a_run_that_cannot_continue():
    tasks = [{"title": "Scan", "status": "done"}]
    assert plan_mod.cut_short_message("N", tasks, can_continue=False).splitlines() == [
        "N.", "Start a new run to carry on."]
