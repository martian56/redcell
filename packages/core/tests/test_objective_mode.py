"""Objective mode: a run with one concrete end condition stops when the orchestrator declares it met."""

import asyncio
import json

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.execution import SimBackend
from redcell_core.engine.kinds import get_kind
from redcell_core.engine.run import objective as obj
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo

FLAG = "THM{v4l3nfl4g_b0ught}"
VALENFLAG = "Buy the hidden Valenflag item in the shop at http://10.0.0.5:5000 and report the flag."


def _call(name, cid=None, **args):
    return {"id": cid or f"c-{name}", "name": name, "arguments": json.dumps(args)}


def _msg(*calls, content=""):
    return {"role": "assistant", "content": content, "tool_calls": list(calls)}


class ScriptLLM:
    def __init__(self, script):
        self.script = list(script)
        self.seen = []

    async def complete(self, messages, tools=None, tool_choice="auto"):
        self.seen.append((list(messages), [t["function"]["name"] for t in tools or []]))
        if not self.script:
            return _msg(_call("finish", summary="done"))
        return self.script.pop(0)


def test_model_decision_is_parsed_from_a_tool_call_or_json():
    tool = _msg(_call("decide_objective", objective_driven=True, objective="Capture the Valenflag flag."))
    assert obj.parse_decision(tool) == (obj.OBJECTIVE, "Capture the Valenflag flag.")
    assert obj.parse_decision({"content": '{"objective_driven": false}'}) == (obj.FULL_ASSESSMENT, "")
    assert obj.parse_decision({"content": 'Sure: {"objective_driven": "yes", "objective": "Get root on box"}'}) == (
        obj.OBJECTIVE, "Get root on box")


def test_unusable_model_answers_give_no_decision():
    assert obj.parse_decision(None) is None
    assert obj.parse_decision({"content": "I think it is a CTF."}) is None
    assert obj.parse_decision({"content": '{"objective_driven": true, "objective": ""}'}) is None
    assert obj.parse_decision({"content": '{"objective": "x"}'}) is None


def test_heuristic_finds_a_concrete_end_condition_only():
    assert obj.heuristic_objective(VALENFLAG, None) == VALENFLAG
    assert obj.heuristic_objective(None, "Lab box. Get a shell on 10.10.10.3 and read root.txt.") == (
        "Get a shell on 10.10.10.3 and read root.txt.")
    assert obj.heuristic_objective("Full web application assessment of the shop.", "Test everything in scope.") is None
    assert obj.heuristic_objective(None, None) is None


def test_flag_candidates_skip_ordinary_braces():
    text = f"body{{color:red}} {{\"a\": 1}} found {FLAG} and flag{{abc123}} and function x(){{return 1}}"
    assert obj.flag_candidates(text) == [FLAG, "flag{abc123}"]
    assert obj.flag_candidates("cat /root/root.txt\n0123456789abcdef0123456789abcdef") == [
        "0123456789abcdef0123456789abcdef"]
    assert obj.flag_candidates("md5 0123456789abcdef0123456789abcdef") == []


def test_result_message_states_the_result_first():
    text = obj.result_message("Capture the flag.", FLAG, ["Found the hidden item id", "Bought it", "Read the flag"])
    lines = text.splitlines()
    assert lines[0] == f"Result: {FLAG}"
    assert "1. Found the hidden item id" in lines and "3. Read the flag" in lines
    assert "\u2014" not in text and "\u2013" not in text


def test_unmet_message_lists_what_was_tried():
    plan = [{"title": "Scan", "status": "done", "note": "2 ports"}, {"title": "Login"}, {"status": "done"}]
    lines = obj.unmet_message("Capture the flag.", "the budget ran out", plan, []).splitlines()
    tried = lines.index("What was tried:")
    assert lines[tried + 1:-1] == ["- Scan (done, 2 ports)", "- Login (pending)"]


def test_unmet_message_without_a_plan():
    lines = obj.unmet_message("Capture the flag.", "the budget ran out", [], []).splitlines()
    assert "No task plan was written before the run ended." in lines
    assert "What was tried:" not in lines


@pytest.mark.parametrize(("candidates", "shown"), [
    (["a", "b", "c", "d"], ["Possible result seen but not confirmed: a, b, c"]),
    ([], []),
])
def test_unmet_message_shows_up_to_three_candidates(candidates, shown):
    lines = obj.unmet_message("Capture the flag.", "the budget ran out", [], candidates).splitlines()
    assert [line for line in lines if line.startswith("Possible result")] == shown


def _runner(instruction=None, brief=None):
    r = LiveRunner(object(), "run-obj")
    r.instruction, r.brief, r.run_name = instruction, brief, "shop"
    return r


async def _quiet(r, monkeypatch, posted=None, events=None):
    async def event(source, typ, text):
        if events is not None:
            events.append(text)

    async def message(text):
        if posted is not None:
            posted.append(text)
        r._last_chat_text = text
        return {"sent": True}

    async def nothing(*a, **k):
        return None

    async def update_plan(args):
        r._plan_tasks = args["tasks"]
        return {"ok": True}

    monkeypatch.setattr(r, "_event", event)
    monkeypatch.setattr(r, "_message_operator", message)
    monkeypatch.setattr(r, "_save_objective", nothing)
    monkeypatch.setattr(r, "_objective_planning_notes", nothing)
    monkeypatch.setattr(r, "_update_plan", update_plan)


NARROW = "Look only at /src/csrf and /src/xss_r. Report what is new compared with the earlier run, then stop."


async def test_the_run_name_is_not_part_of_the_objective_question():
    r = _runner(instruction=NARROW)
    r.run_name = "Full assessment"
    assert NARROW in r._objective_question() and "Full assessment" not in r._objective_question()


@pytest.mark.parametrize("kind", ["code", "network", "general", "osint", "mobile"])
def test_the_run_name_is_not_given_to_the_orchestrator_as_an_objective(kind):
    r = _runner(instruction=NARROW, brief="Report the three most serious bugs, then stop.")
    r.run_name, r.kind, r._kindspec = "Full assessment", kind, get_kind(kind)
    system = r._orchestrator_preamble()[0]["content"]
    assert "Full assessment" not in system
    assert f"This run's instructions: {NARROW}" in system
    assert "Engagement brief: Report the three most serious bugs, then stop." in system
    assert "state the limit in every executor objective" in system


def test_a_run_without_instructions_or_brief_is_a_full_assessment():
    assert "Objective: a full assessment of what is in scope" in _runner()._orchestrator_preamble()[0]["content"]
    briefed = _runner(brief="Find the admin panel.")._orchestrator_preamble()[0]["content"]
    assert "Objective: do what the engagement brief below asks for" in briefed


async def test_the_model_decides_objective_mode_at_run_start(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    await _quiet(r, monkeypatch)
    asked = []

    async def complete(messages, tools, source="orchestrator"):
        asked.append((messages, tools))
        return _msg(_call("decide_objective", objective_driven=True, objective="Capture the Valenflag flag."))

    monkeypatch.setattr(r, "_complete", complete)
    await r._decide_objective()
    state = r._objective_state()
    assert state.mode == obj.OBJECTIVE and state.text == "Capture the Valenflag flag." and state.source == "model"
    assert VALENFLAG in asked[0][0][-1]["content"]
    assert "objective_met" in [t["function"]["name"] for t in r._objective_tools([])]
    assert "Capture the Valenflag flag." in r._objective_preamble()


async def test_model_saying_full_assessment_is_respected(monkeypatch):
    r = _runner(instruction="Find a flag or anything else wrong with the whole shop, as a full assessment.")
    await _quiet(r, monkeypatch)

    async def complete(messages, tools, source="orchestrator"):
        return _msg(_call("decide_objective", objective_driven=False))

    monkeypatch.setattr(r, "_complete", complete)
    await r._decide_objective()
    assert r._objective_state().mode == obj.FULL_ASSESSMENT
    assert r._objective_tools([]) == [] and r._objective_preamble() is None


@pytest.mark.parametrize("answer", ["error", {"role": "assistant", "content": "no idea"}])
async def test_heuristic_is_the_fallback_when_the_model_gives_nothing_usable(monkeypatch, answer):
    r = _runner(instruction=VALENFLAG)
    await _quiet(r, monkeypatch)

    async def complete(messages, tools, source="orchestrator"):
        if answer == "error":
            raise RuntimeError("provider down")
        return answer

    monkeypatch.setattr(r, "_complete", complete)
    await r._decide_objective()
    state = r._objective_state()
    assert state.mode == obj.OBJECTIVE and state.source == "heuristic" and "Valenflag" in state.text


async def test_no_brief_or_instruction_skips_the_decision(monkeypatch):
    r = _runner()
    await _quiet(r, monkeypatch)

    async def complete(*a, **k):
        raise AssertionError("no model call expected")

    monkeypatch.setattr(r, "_complete", complete)
    await r._decide_objective()
    assert r._objective_state().mode == obj.FULL_ASSESSMENT


async def test_a_stored_decision_is_reused_and_a_met_objective_reopens_as_broader_work(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    await _quiet(r, monkeypatch)

    async def complete(*a, **k):
        raise AssertionError("no model call expected")

    monkeypatch.setattr(r, "_complete", complete)
    r._objective_stored = {"mode": "objective", "text": "Capture the flag.", "source": "model", "met": True,
                           "result": FLAG, "steps": ["a"], "delivered": True, "closed": True}
    await r._decide_objective()
    assert not r._objective_active() and r._objective_tools([]) == []
    note = r._objective_reopened_note()
    assert FLAG in note and "no longer limited" in note
    assert r._objective_reopened_note() is None


async def test_objective_met_stops_dispatch_and_winds_down_executors(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    posted, events = [], []
    await _quiet(r, monkeypatch, posted, events)
    monkeypatch.setattr(obj, "WIND_DOWN_SECONDS", 0.2)
    r._objective = obj.ObjectiveState(mode=obj.OBJECTIVE, text="Capture the Valenflag flag.", source="model")
    r._plan_tasks = [{"id": "t1", "title": "Find the hidden item", "status": "done", "note": ""},
                     {"id": "t2", "title": "Test the login form", "status": "pending", "note": ""}]
    stopped = asyncio.Event()

    async def executor():
        try:
            await asyncio.sleep(60)
        finally:
            stopped.set()

    task = asyncio.create_task(executor())
    r._executor_tasks.add(task)
    await asyncio.sleep(0)

    missing = await r._dispatch("objective_met", {"result": FLAG, "steps": []})
    assert "steps are required" in missing["error"] and not r._objective_met

    out = await r._dispatch("objective_met", {"result": FLAG, "steps": ["1. Found item 13 in the API", "Bought it"]})
    assert out["ok"] and r._objective_met and stopped.is_set() and task.done()
    assert posted[0].splitlines()[0] == f"Result: {FLAG}"
    assert "1. Found item 13 in the API" in posted[0]
    assert r._plan_tasks[1]["status"] == "dropped" and r._plan_tasks[0]["status"] == "done"
    assert await r._stopped()
    assert (await r._dispatch("delegate", {"agent": "web", "objective": "test login"}))["skipped"]
    assert not r._executor_tasks or all(t.done() for t in r._executor_tasks)
    again = await r._dispatch("objective_met", {"result": FLAG, "steps": ["x"]})
    assert "already" in again["error"]


async def test_act_ends_the_loop_and_skips_later_calls_after_objective_met(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    await _quiet(r, monkeypatch)
    r._objective = obj.ObjectiveState(mode=obj.OBJECTIVE, text="Capture the flag.", source="model")
    called = []
    real = r._dispatch

    async def dispatch(name, args, **kw):
        called.append(name)
        if name == "objective_met":
            return await real(name, args)
        return {"ok": True}

    async def no_decision(*a, **k):
        return None

    monkeypatch.setattr(r, "_dispatch", dispatch)
    monkeypatch.setattr(r, "_decision_open", no_decision)
    monkeypatch.setattr(r, "_decision_close", no_decision)
    pending = _msg(_call("objective_met", "c1", result=FLAG, steps=["bought it"]),
                   _call("delegate", "c2", agent="web", objective="more"),
                   _call("record_loot", "c3", label="flag", value=FLAG))
    out = await r._act({"messages": [], "pending": pending})
    assert out["done"] is True
    assert called == ["objective_met", "record_loot"]
    skipped = json.loads(out["messages"][1]["content"])
    assert skipped["skipped"] is True


async def test_full_assessment_does_not_offer_or_accept_objective_met(monkeypatch):
    r = _runner()
    await _quiet(r, monkeypatch)
    out = await r._dispatch("objective_met", {"result": "x", "steps": ["y"]})
    assert "no single objective" in out["error"] and not r._objective_met
    assert r._objective_tools([{"function": {"name": "finish"}}]) == [{"function": {"name": "finish"}}]
    r._objective_watch(f"report {FLAG}")
    assert r._objective_reminder() is None


async def test_a_flag_in_results_prompts_the_orchestrator_once(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    r._objective = obj.ObjectiveState(mode=obj.OBJECTIVE, text="Capture the flag.", source="model")
    r._objective_watch(f"[Executor web finished] bought item 13, page shows {FLAG}")
    first = r._objective_reminder()
    assert FLAG in first and "objective_met" in first
    assert r._objective_reminder() is None


async def test_an_unmet_objective_run_says_what_was_tried_and_why_it_ended(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    posted = []
    await _quiet(r, monkeypatch, posted)
    r._objective = obj.ObjectiveState(mode=obj.OBJECTIVE, text="Capture the flag.", source="model")
    r._plan_tasks = [{"id": "t1", "title": "Enumerate the shop API", "status": "done", "note": "item 13 hidden"}]
    r._objective_watch(f"loot {FLAG}")
    await r._objective_closing("the operator stopped the run")
    text = posted[0]
    assert text.startswith("Objective not met: Capture the flag.")
    assert "the operator stopped the run" in text and "Enumerate the shop API (done, item 13 hidden)" in text
    assert FLAG in text
    posted.clear()
    await r._objective_closing(None)
    assert posted == []


async def _session_run(instruction):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "ObjT", "client": "C", "scope": ["10.0.0.5"],
                                             "targets": ["http://10.0.0.5:5000"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "instruction": instruction})
        return ses.id, run.id


async def _cleanup(sid):
    from redcell_core.models import Agent, AgentEdge, ChatMessage, Event
    from redcell_core.models import Run as _Run
    from redcell_core.models import Session as _Session
    from sqlalchemy import delete, select
    async with session_scope() as s:
        rids = list((await s.scalars(select(_Run.id).where(_Run.session_id == sid))).all())
        for m in (Agent, AgentEdge, ChatMessage, Event):
            await s.execute(delete(m).where(m.run_id.in_(rids)))
        await s.execute(delete(_Run).where(_Run.session_id == sid))
        await s.execute(delete(_Session).where(_Session.id == sid))


async def _drive(rid, llm):
    from redcell_core.config import settings as _s
    _s.checkpoint_enabled = False
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, rid)
    runner.llm = llm
    runner.backend = SimBackend()
    await asyncio.wait_for(runner.run(), timeout=60)
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        chat = await chat_repo.list_for_run(s, rid)
    return run, chat


async def test_an_objective_run_ends_completed_with_the_result_in_chat():
    sid, rid = await _session_run(VALENFLAG)
    llm = ScriptLLM([
        _msg(_call("decide_objective", objective_driven=True, objective="Capture the Valenflag flag.")),
        _msg(_call("record_loot", "c1", kind="flag", label="Valenflag", value=FLAG),
             _call("objective_met", "c2", result=FLAG, steps=["Listed products through the API", "Bought item 13"]),
             _call("delegate", "c3", agent="web", objective="test the rest of the app")),
    ])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "completed" and run.phase == "Reporting"
        assert run.planner["objective"]["met"] is True and run.planner["objective"]["result"] == FLAG
        assistant = [m.text for m in chat if m.role == "assistant"]
        assert assistant[-1].splitlines()[0] == f"Result: {FLAG}"
        assert "objective_met" in llm.seen[1][1]
        assert [tools for _, tools in llm.seen[2:]] == [["record_lessons"]]
    finally:
        await _cleanup(sid)


async def test_a_full_assessment_run_is_unchanged():
    sid, rid = await _session_run("Run a full assessment of the shop.")
    llm = ScriptLLM([
        _msg(_call("decide_objective", objective_driven=False)),
        _msg(_call("finish", "c1", summary="Assessment done, nothing found.")),
    ])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "completed"
        assert run.planner["objective"]["mode"] == "full"
        assert "objective_met" not in llm.seen[1][1]
        assert not any("OBJECTIVE MODE" in str(m.get("content")) for m in llm.seen[1][0])
        assert [m.text for m in chat if m.role == "assistant"] == ["Assessment done, nothing found."]
    finally:
        await _cleanup(sid)


async def test_an_objective_run_out_of_budget_explains_itself():
    sid, rid = await _session_run(VALENFLAG)
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        run.budget_tokens = 100

    class BudgetLLM(ScriptLLM):
        async def complete(self, messages, tools=None, tool_choice="auto"):
            out = await super().complete(messages, tools, tool_choice)
            return {**out, "usage_tokens": 60}

    llm = BudgetLLM([
        _msg(_call("decide_objective", objective_driven=True, objective="Capture the Valenflag flag.")),
        _msg(_call("update_plan", "c1", tasks=[{"title": "Map the shop API", "status": "in_progress"}])),
    ])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "stopped"
        last = [m.text for m in chat if m.role == "assistant"][-1]
        assert last.startswith("Objective not met: Capture the Valenflag flag.")
        assert "token budget ran out" in last and "Map the shop API" in last
        assert not any(m.text.startswith("Stopped at the budget limit") for m in chat)
    finally:
        await _cleanup(sid)


def test_an_explicit_full_assessment_instruction_wins_over_an_objective_in_the_brief():
    assert obj.heuristic_objective("Run a full web application assessment.", "Capture the flag.") is None
    assert obj.heuristic_objective("Test everything in scope.", "Get root.txt from the box.") is None
    assert obj.heuristic_objective("Look at the shop.", "Capture the flag.") == "Capture the flag."


async def test_restart_after_met_finishes_delivery_once_instead_of_reopening(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    posted = []
    await _quiet(r, monkeypatch, posted)
    r._objective_stored = {"mode": "objective", "text": "Capture the flag.", "source": "model", "met": True,
                           "result": FLAG, "steps": ["Bought item 13"], "delivered": False, "closed": False}
    await r._decide_objective()
    assert r._objective_met and await r._stopped()
    assert r._objective_reopened_note() is None
    assert len(posted) == 1 and posted[0].startswith(f"Result: {FLAG}")
    assert r._objective_state().delivered
    await r._deliver_objective_result()
    assert len(posted) == 1

    again = _runner(instruction=VALENFLAG)
    reposted = []
    await _quiet(again, monkeypatch, reposted)
    again._objective_stored = {**r._objective_state().to_json()}
    await again._decide_objective()
    assert again._objective_met and reposted == []


async def test_a_closed_met_objective_is_an_operator_reopen(monkeypatch):
    r = _runner(instruction=VALENFLAG)
    posted = []
    await _quiet(r, monkeypatch, posted)
    r._objective_stored = {"mode": "objective", "text": "Capture the flag.", "source": "model", "met": True,
                           "result": FLAG, "steps": ["a"], "delivered": True, "closed": True}
    await r._decide_objective()
    assert not r._objective_met and posted == []
    assert "no longer limited" in r._objective_reopened_note()


async def test_reports_returned_by_await_executors_are_watched_too():
    r = _runner(instruction=VALENFLAG)
    r._objective = obj.ObjectiveState(mode=obj.OBJECTIVE, text="Capture the flag.", source="model")
    r._executor_reports.append({"agent": "web", "report": {"summary": f"bought it, page shows {FLAG}"}})
    out = await r._await_executors()
    assert out["executor_reports"]
    assert FLAG in r._objective_reminder()


async def test_a_recovered_met_run_completes_with_the_result_posted_once():
    sid, rid = await _session_run(VALENFLAG)
    async with session_scope() as s:
        await runs_repo.merge_planner(s, rid, {"objective": {
            "mode": "objective", "text": "Capture the flag.", "source": "model", "met": True,
            "result": FLAG, "steps": ["Bought item 13"], "delivered": False, "closed": False}})
    llm = ScriptLLM([])
    try:
        run, chat = await _drive(rid, llm)
        assert run.status == "completed" and [tools for _, tools in llm.seen] == [["record_lessons"]]
        results = [m.text for m in chat if m.role == "assistant" and m.text.startswith("Result: ")]
        assert len(results) == 1 and FLAG in results[0]
        assert run.planner["objective"]["delivered"] is True and run.planner["objective"]["closed"] is True
    finally:
        await _cleanup(sid)


async def _executor_runner(monkeypatch, sid, rid):
    from redcell_core.repositories import agents as agents_repo
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    r = LiveRunner(bus, rid)
    r.session_id = sid
    async with session_scope() as s:
        root = await agents_repo.add(s, {"run_id": rid, "name": "orchestrator", "role": "root",
                                         "status": "running", "action": "", "calls": 0})
    r.orch_id = root.id

    async def nothing(*a, **k):
        return None

    async def preamble(*a, **k):
        return [{"role": "user", "content": "go"}]

    async def not_stopped():
        return False

    for name in ("_event", "_gate", "_decision_close", "_record_coverage_for_command", "_capture_traffic"):
        monkeypatch.setattr(r, name, nothing)
    monkeypatch.setattr(r, "_decision_open", nothing)
    monkeypatch.setattr(r, "_executor_preamble", preamble)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    return r


async def _tool_shells(sid):
    from redcell_core.repositories import shells as shells_repo
    async with session_scope() as s:
        return [sh for sh in await shells_repo.list_for_session(s, sid) if sh.kind == "tool"]


async def test_an_executor_starts_nothing_new_once_the_objective_is_met(monkeypatch):
    sid, rid = await _session_run(VALENFLAG)
    try:
        r = await _executor_runner(monkeypatch, sid, rid)
        ran = []

        async def complete(messages, tools, source="orchestrator"):
            r._objective_met = True
            return _msg(_call("run_command", "c1", command="curl http://10.0.0.5:5000/admin"),
                        _call("report", "c2", summary=f"got {FLAG}"))

        async def exec_(command, on_output=None):
            ran.append(command)

        monkeypatch.setattr(r, "_complete", complete)
        monkeypatch.setattr(r, "_exec", exec_)
        out = await r._delegate("web", "buy the item", budget=5)
        assert ran == [] and FLAG in out["summary"]
        assert [sh.status for sh in await _tool_shells(sid)] == ["idle"]
    finally:
        await _cleanup(sid)


async def test_a_cancelled_executor_still_closes_its_tool_shell(monkeypatch):
    sid, rid = await _session_run(VALENFLAG)
    try:
        r = await _executor_runner(monkeypatch, sid, rid)
        waiting = asyncio.Event()

        async def complete(messages, tools, source="orchestrator"):
            waiting.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(r, "_complete", complete)
        task = asyncio.create_task(r._delegate("web", "buy the item", budget=5))
        await asyncio.wait_for(waiting.wait(), timeout=10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert [sh.status for sh in await _tool_shells(sid)] == ["idle"]
    finally:
        await _cleanup(sid)


def test_normalize_steps_keeps_ip_and_version_numbers():
    steps = [
        "10.0.0.5 was scanned with nmap",
        "2.4.49 is the Apache version",
        "1. Found login page",
        "2) Tested credentials",
        "- Extracted flag",
        "* Wrote report",
        "3.",
        "-",
    ]
    assert obj.normalize_steps(steps) == [
        "10.0.0.5 was scanned with nmap",
        "2.4.49 is the Apache version",
        "Found login page",
        "Tested credentials",
        "Extracted flag",
        "Wrote report",
    ]
