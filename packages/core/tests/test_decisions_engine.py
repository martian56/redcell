"""Per-step decision records from the orchestrator and executor loops (issues #294, #296, #298)."""

import json

import pytest
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.runner import LiveRunner, _decision_outcome, _decision_summary
from redcell_core.models import Run
from sqlalchemy import select
from sqlalchemy.exc import OperationalError


def _runner() -> LiveRunner:
    return LiveRunner(object(), "run-loop")


def _frame(body: str, nonce: str = "abc123") -> str:
    return f"[REDCELL:UNTRUSTED {nonce}]\n{body}\n[REDCELL:/UNTRUSTED {nonce}]"


class TestDecisionSummary:
    def test_dict_is_serialized(self):
        assert _decision_summary({"recorded": True}) == '{"recorded": true}'

    def test_untrusted_frame_is_stripped(self):
        out = _decision_summary(_frame("uid=0(root) gid=0(root)"))
        assert out == "uid=0(root) gid=0(root)"
        assert "REDCELL" not in out

    def test_long_output_is_capped(self):
        out = _decision_summary(_frame("A" * 5000))
        assert len(out) == 4000

    def test_empty_result(self):
        assert _decision_summary("") == ""


class TestDecisionOutcome:
    def test_plain_dict_is_ok(self):
        assert _decision_outcome({"recorded": True}) == "ok"

    def test_error_key_is_error(self):
        assert _decision_outcome({"error": "unknown tool x"}) == "error"

    def test_blocked_key_is_blocked(self):
        assert _decision_outcome({"blocked": True, "reason": "rule"}) == "blocked"

    def test_interrupted_key_is_interrupted(self):
        assert _decision_outcome({"interrupted": True, "output": ""}) == "interrupted"

    def test_blocked_text_is_blocked(self):
        assert _decision_outcome("blocked: the scope guardrail refused a destructive command") == "blocked"

    def test_scope_errors_are_blocked(self):
        assert _decision_outcome({"error": "target 'x.com' is out of scope (a.com); pick one"}) == "blocked"
        assert _decision_outcome("command targets out-of-scope host(s) 8.8.8.8 (scope: a.com)") == "blocked"
        for reason in ("denied by interception rule", "denied by operator",
                       "was not approved in time and did not run", "cancelled because the run stopped"):
            assert _decision_outcome({"error": f"tool call 'delegate' {reason}"}) == "blocked"

    def test_framed_json_error_is_error(self):
        assert _decision_outcome(_frame(json.dumps({"error": "nmap failed"}))) == "error"

    def test_truncated_json_error_is_error(self):
        text = json.dumps({"error": "boom", "output": "x" * 5000})[:4000]
        assert _decision_outcome(_frame(text)) == "error"

    def test_framed_json_interrupted(self):
        assert _decision_outcome(_frame(json.dumps({"interrupted": True}))) == "interrupted"

    def test_plain_output_is_ok(self):
        assert _decision_outcome(_frame("PORT   STATE SERVICE\n22/tcp open  ssh")) == "ok"
        assert _decision_outcome("") == "ok"


def _record_decisions(monkeypatch, r: LiveRunner):
    opened: list[dict] = []
    closed: list[dict] = []

    async def fake_open(agent, tool, args, *, intent="", rationale="", parent_id=None, tokens=0):
        dec_id = f"dec-{len(opened) + 1}"
        opened.append({"id": dec_id, "agent": agent, "tool": tool, "args": args, "intent": intent,
                       "rationale": rationale, "parent_id": parent_id, "tokens": tokens})
        return dec_id

    async def fake_close(decision_id, result, *, outcome=None):
        closed.append({"id": decision_id, "result": result, "outcome": outcome,
                       "current": runner_mod._current_decision.get()})

    monkeypatch.setattr(r, "_decision_open", fake_open)
    monkeypatch.setattr(r, "_decision_close", fake_close)
    return opened, closed


async def test_act_opens_and_closes_one_decision_per_tool_call(monkeypatch):
    r = _runner()
    opened, closed = _record_decisions(monkeypatch, r)
    seen: list[tuple[str, str | None]] = []

    async def fake_dispatch(name, args):
        seen.append((name, runner_mod._current_decision.get()))
        return {"ok": True}

    monkeypatch.setattr(r, "_dispatch", fake_dispatch)
    out = await r._act({"messages": [], "pending": {
        "content": "Recon first, then record what we have.",
        "usage_tokens": 321,
        "tool_calls": [
            {"id": "c1", "name": "delegate", "arguments": json.dumps({"agent": "recon", "objective": "scan"})},
            {"id": "c2", "name": "set_phase", "arguments": "{}"},
            {"id": "c3", "name": "finish", "arguments": "{}"},
        ],
    }})
    assert out["done"] is True
    assert [o["tool"] for o in opened] == ["delegate", "set_phase", "finish"]
    assert all(o["agent"] == "orchestrator" for o in opened)
    assert [o["tokens"] for o in opened] == [321, 0, 0]
    assert opened[0]["rationale"] == "Recon first, then record what we have."
    assert opened[0]["args"] == {"agent": "recon", "objective": "scan"}
    assert seen == [("delegate", "dec-1"), ("set_phase", "dec-2"), ("finish", "dec-3")]
    assert [c["id"] for c in closed] == ["dec-1", "dec-2", "dec-3"]
    assert all(c["result"] == {"ok": True} for c in closed)
    assert runner_mod._current_decision.get() is None


async def test_act_rationale_falls_back_to_args(monkeypatch):
    r = _runner()
    opened, _ = _record_decisions(monkeypatch, r)

    async def fake_dispatch(name, args):
        return {"recorded": True}

    monkeypatch.setattr(r, "_dispatch", fake_dispatch)
    await r._act({"messages": [], "pending": {"tool_calls": [
        {"id": "c1", "name": "record_finding", "arguments": json.dumps({"title": "x", "rationale": "seen in banner"})},
    ]}})
    assert opened[0]["rationale"] == "seen in banner"


async def test_act_closes_decision_and_resets_context_when_dispatch_raises(monkeypatch):
    r = _runner()
    opened, closed = _record_decisions(monkeypatch, r)

    async def boom(name, args):
        raise RuntimeError("dispatch exploded")

    monkeypatch.setattr(r, "_dispatch", boom)
    with pytest.raises(RuntimeError):
        await r._act({"messages": [], "pending": {"tool_calls": [
            {"id": "c1", "name": "set_phase", "arguments": "{}"},
        ]}})
    assert closed == [{"id": "dec-1", "result": {"error": "dispatch exploded"}, "outcome": None,
                       "current": "dec-1"}]
    assert runner_mod._current_decision.get() is None


async def _act_once(r, name, arguments):
    out = await r._act({"messages": [], "pending": {"tool_calls": [
        {"id": "c1", "name": name, "arguments": arguments}]}})
    assert [m["role"] for m in out["messages"]] == ["tool"]
    return out


@pytest.mark.parametrize("port", [None, "abc", [4444]])
async def test_act_returns_a_bad_argument_value_to_the_model(monkeypatch, port):
    r = _runner()
    _, closed = _record_decisions(monkeypatch, r)
    out = await _act_once(r, "start_listener", json.dumps({"port": port}))
    assert out["done"] is False
    assert json.loads(out["messages"][0]["content"])["error"].startswith("start_listener failed: ")
    assert "error" in closed[0]["result"]
    assert runner_mod._current_decision.get() is None


@pytest.mark.parametrize("raw", ['{"agent": "web", "objective": "test the lo', '["web", "test the login"]', '"web"'])
async def test_act_does_not_run_a_tool_with_unusable_arguments(monkeypatch, raw):
    r = _runner()
    opened, closed = _record_decisions(monkeypatch, r)
    launched = []
    monkeypatch.setattr(r, "_launch_executor", lambda *a, **k: launched.append(a) or {"launched": "web"})
    out = await _act_once(r, "delegate", raw)
    assert launched == []
    assert "delegate was not run" in json.loads(out["messages"][0]["content"])["error"]
    assert opened[0]["args"] == raw
    assert "error" in closed[0]["result"]


async def test_act_survives_deeply_nested_arguments(monkeypatch):
    r = _runner()
    _record_decisions(monkeypatch, r)
    raw = '{"a":' * 200000
    out = await _act_once(r, "delegate", raw)
    assert "delegate was not run" in json.loads(out["messages"][0]["content"])["error"]
    sent = LiveRunner._assistant_msg({"tool_calls": [{"id": "c1", "name": "delegate", "arguments": raw}]})
    assert sent["tool_calls"][0]["function"]["arguments"] == "{}"


@pytest.mark.parametrize("raw", ['{"summary": "all do', '{"summary": 5}'])
async def test_a_failed_finish_does_not_end_the_run(monkeypatch, raw):
    r = _runner()
    _record_decisions(monkeypatch, r)

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(r, "_foothold_block", noop)
    monkeypatch.setattr(r, "_event", noop)
    monkeypatch.setattr(r, "_await_executors", noop)
    monkeypatch.setattr(r, "_post_closing_summary", noop)
    out = await _act_once(r, "finish", raw)
    assert out["done"] is False
    assert "error" in json.loads(out["messages"][0]["content"])
    out = await _act_once(r, "finish", '{"summary": "all done"}')
    assert out["done"] is True


@pytest.mark.parametrize("raw", ["", None, "null", "{}"])
async def test_act_accepts_a_call_without_arguments(monkeypatch, raw):
    r = _runner()
    _record_decisions(monkeypatch, r)
    seen = []

    async def fake_dispatch(name, args):
        seen.append(args)
        return {"ok": True}

    monkeypatch.setattr(r, "_dispatch", fake_dispatch)
    await _act_once(r, "list_shells", raw)
    assert seen == [{}]


@pytest.mark.parametrize("args", [{}, {"objective": None}, {"objective": "  "}])
async def test_delegate_needs_an_objective(monkeypatch, args):
    r = _runner()
    _record_decisions(monkeypatch, r)
    out = await _act_once(r, "delegate", json.dumps(args))
    assert "objective" in json.loads(out["messages"][0]["content"])["error"]
    assert not r._executor_tasks


async def test_a_value_the_database_refuses_goes_back_to_the_model(monkeypatch):
    r = _runner()
    _record_decisions(monkeypatch, r)

    async def refused(name, args):
        async with session_scope() as s:
            await s.execute(select(Run.id).where(Run.name == "a\x00b"))

    monkeypatch.setattr(r, "_dispatch", refused)
    out = await _act_once(r, "record_finding", "{}")
    error = json.loads(out["messages"][0]["content"])["error"]
    assert "invalid byte sequence" in error
    assert "SELECT" not in error


async def test_a_lost_database_still_ends_the_run(monkeypatch):
    r = _runner()
    _record_decisions(monkeypatch, r)

    async def down(name, args):
        raise OperationalError("SELECT 1", {}, ConnectionRefusedError("connection refused"))

    monkeypatch.setattr(r, "_dispatch", down)
    with pytest.raises(OperationalError):
        await _act_once(r, "record_finding", "{}")


@pytest.mark.parametrize("raw,sent", [('{"objective": "test the lo', "{}"), ('["web"]', "{}"), ("", "{}"),
                                      ('{"objective": "x"}', '{"objective": "x"}')])
def test_unusable_arguments_are_not_replayed_to_the_provider(raw, sent):
    out = LiveRunner._assistant_msg({"tool_calls": [{"id": "c1", "name": "delegate", "arguments": raw}]})
    assert out["tool_calls"][0]["function"]["arguments"] == sent


async def test_executor_carries_on_after_malformed_tool_calls(monkeypatch):
    r = _runner()
    _record_decisions(monkeypatch, r)
    replies = [
        {"tool_calls": [{"id": "e1", "name": "run_command", "arguments": '{"command": "id'},
                        {"id": "e2", "name": "report", "arguments": json.dumps(
                            {"summary": "early", "finding": "sql injection"})}]},
        {"tool_calls": [{"id": "e3", "name": "report", "arguments": json.dumps({"summary": "nothing open"})}]},
    ]
    seen = []

    async def fake_complete(messages, tools, source="orchestrator"):
        seen.append(list(messages))
        return replies.pop(0)

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def nothing():
        return ""

    monkeypatch.setattr(r, "_complete", fake_complete)
    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_event", noop)
    monkeypatch.setattr(r, "_available_tools", nothing)
    monkeypatch.setattr(r, "_delegate_context", nothing)
    out = await r._delegate("recon", "map the target")
    assert out["summary"] == "nothing open"
    results = [m for m in seen[1] if m.get("role") == "tool"]
    assert [m["tool_call_id"] for m in results] == ["e1", "e2"]
    assert "run_command was not run" in results[0]["content"]
    assert "report failed" in results[1]["content"]


def _script_executor(monkeypatch, r, replies):
    seen = []

    async def fake_complete(messages, tools, source="orchestrator"):
        seen.append(list(messages))
        return replies.pop(0)

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def nothing():
        return ""

    monkeypatch.setattr(r, "_complete", fake_complete)
    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_event", noop)
    monkeypatch.setattr(r, "_available_tools", nothing)
    monkeypatch.setattr(r, "_delegate_context", nothing)
    return seen


async def test_a_report_for_an_unknown_finding_goes_back_to_the_executor(monkeypatch):
    r = _runner()
    _, closed = _record_decisions(monkeypatch, r)
    seen = _script_executor(monkeypatch, r, [
        {"tool_calls": [{"id": "e1", "name": "report", "arguments": json.dumps(
            {"summary": "early", "finding": {"id": "RC-ffffffff", "title": "SQL injection"}})}]},
        {"tool_calls": [{"id": "e2", "name": "report", "arguments": json.dumps({"summary": "second try"})}]},
    ])
    out = await r._delegate("recon", "map the target")
    assert out["summary"] == "second try"
    assert out["findings"] == []
    reply = [m for m in seen[1] if m.get("role") == "tool"]
    assert [m["tool_call_id"] for m in reply] == ["e1"]
    assert "no open finding RC-ffffffff" in reply[0]["content"]
    assert closed[0]["outcome"] == "error"


async def test_an_empty_report_is_answered_before_the_closing_request(monkeypatch):
    r = _runner()
    _record_decisions(monkeypatch, r)
    seen = _script_executor(monkeypatch, r, [
        {"tool_calls": [{"id": "e1", "name": "report", "arguments": "{}"}]},
        {"content": "closing summary"},
    ])
    out = await r._delegate("recon", "map the target")
    assert out["summary"] == "closing summary"
    assert [m["tool_call_id"] for m in seen[1] if m.get("role") == "tool"] == ["e1"]


async def test_a_rejected_report_is_recorded_as_an_error(monkeypatch):
    r = _runner()
    _, closed = _record_decisions(monkeypatch, r)
    _script_executor(monkeypatch, r, [
        {"tool_calls": [{"id": "e1", "name": "report", "arguments": '{"summary": "don'}]},
        {"tool_calls": [{"id": "e2", "name": "report", "arguments": json.dumps({"summary": "nothing open"})}]},
    ])
    out = await r._delegate("recon", "map the target")
    assert out["summary"] == "nothing open"
    assert "report was not run" in closed[0]["result"]["error"]
    assert closed[1]["result"] == "nothing open"


async def test_a_report_whose_finding_failed_is_not_accepted(monkeypatch):
    r = _runner()
    _record_decisions(monkeypatch, r)
    _script_executor(monkeypatch, r, [
        {"tool_calls": [{"id": "e1", "name": "report", "arguments": json.dumps(
            {"summary": "early", "finding": "sql injection"})}]},
        {"content": ""},
        {"content": "closing summary"},
    ])
    out = await r._delegate("recon", "map the target")
    assert out["summary"] == "closing summary"


async def test_executor_steps_are_children_of_the_delegate_decision(monkeypatch):
    r = _runner()
    opened, closed = _record_decisions(monkeypatch, r)
    replies = [{
        "content": "Probe, then report.",
        "usage_tokens": 77,
        "tool_calls": [
            {"id": "e1", "name": "run_command",
             "arguments": json.dumps({"command": "rm -rf /", "rationale": "clean up"})},
            {"id": "e2", "name": "report", "arguments": json.dumps({"summary": "nothing open"})},
        ],
    }]

    async def fake_complete(messages, tools, source="orchestrator"):
        return replies.pop(0)

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def no_tools():
        return ""

    monkeypatch.setattr(r, "_complete", fake_complete)
    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_event", noop)
    monkeypatch.setattr(r, "_available_tools", no_tools)
    monkeypatch.setattr(r, "_delegate_context", no_tools)

    token = runner_mod._current_decision.set("dec-parent")
    try:
        out = await r._delegate("recon", "map the target")
    finally:
        runner_mod._current_decision.reset(token)

    assert out["summary"] == "nothing open"
    assert [o["tool"] for o in opened] == ["run_command", "report"]
    assert all(o["agent"] == "recon" and o["intent"] == "map the target" for o in opened)
    assert all(o["parent_id"] == "dec-parent" for o in opened)
    assert [o["tokens"] for o in opened] == [77, 0]
    assert opened[0]["rationale"] == "clean up"
    assert opened[1]["rationale"] == "Probe, then report."
    assert closed[0]["id"] == "dec-1"
    assert closed[0]["result"].startswith("blocked")
    assert closed[0]["current"] == "dec-parent"
    assert closed[1] == {"id": "dec-2", "result": "nothing open", "outcome": None, "current": "dec-parent"}


async def test_decision_open_swallows_database_errors(monkeypatch):
    r = _runner()

    async def broken(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(runner_mod.decisions_repo, "open", broken)
    assert await r._decision_open("orchestrator", "delegate", {"agent": "x"}) is None


async def test_decision_close_swallows_database_errors(monkeypatch):
    r = _runner()

    async def broken(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(runner_mod.decisions_repo, "close", broken)
    await r._decision_close("dec-x", {"ok": True})
    await r._decision_close(None, {"ok": True})


async def test_decision_round_trip_and_finding_link(monkeypatch):
    from redcell_core.db import session_scope
    from redcell_core.models import Decision, Finding
    from redcell_core.repositories import ids

    r = LiveRunner(object(), ids.new_id("run-dec"))
    r.session_id = ids.new_id("ses-dec")

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(r, "_event", noop)
    dec_id = await r._decision_open("orchestrator", "record_finding", {"title": "Open redis"},
                                    rationale="unauthenticated PING", tokens=12)
    assert dec_id is not None
    token = runner_mod._current_decision.set(dec_id)
    try:
        res = await r._record_finding({"title": "Open redis", "severity": "info",
                                       "location": "10.9.8.7:6379"})
    finally:
        runner_mod._current_decision.reset(token)
    await r._decision_close(dec_id, res)

    async with session_scope() as s:
        row = await s.get(Decision, dec_id)
        finding = await s.get(Finding, res["id"])
    assert row.outcome == "ok"
    assert row.run_id == r.run_id and row.session_id == r.session_id
    assert json.loads(row.args) == {"title": "Open redis"}
    assert res["id"] in row.result_summary
    assert finding.decision_id == dec_id
