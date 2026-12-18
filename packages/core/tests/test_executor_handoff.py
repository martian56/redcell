"""Executor handoff: per-task step budget, forced closing report, the engine's
command record, playbook selection into executor context, and the list_skills tool."""

from __future__ import annotations

from redcell_core.engine import runner as runner_mod
from redcell_core.engine.run.executor import (
    MAX_EXEC_STEPS,
    _clamp_exec_steps,
    _render_command_record,
)
from redcell_core.engine.runner import LiveRunner


def _runner(kind: str = "general") -> LiveRunner:
    r = LiveRunner(object(), "run-handoff")
    r.kind = kind
    return r


def test_clamp_exec_steps_defaults_and_bounds():
    assert _clamp_exec_steps(None) == MAX_EXEC_STEPS
    assert _clamp_exec_steps("not a number") == MAX_EXEC_STEPS
    assert _clamp_exec_steps(2) == 4
    assert _clamp_exec_steps(0) == 4
    assert _clamp_exec_steps(100) == 30
    assert _clamp_exec_steps(15) == 15
    assert _clamp_exec_steps(4) == 4
    assert _clamp_exec_steps(30) == 30


def test_render_command_record_order_cap_truncation_status():
    assert _render_command_record([]) == ""

    records = [(f"cmd{i}", "exit 0") for i in range(20)]
    out = _render_command_record(records)
    lines = out.splitlines()
    assert lines[0].startswith("Commands the executor ran")
    assert len(lines) == 1 + 15
    assert "cmd5" in out
    assert "cmd19" in out
    assert "cmd4" not in out

    long_cmd = "a" * 200
    only = _render_command_record([(long_cmd, "exit 1")])
    assert "a" * 160 in only
    assert "a" * 161 not in only

    statuses = _render_command_record([("x", "blocked"), ("y", "interrupted"), ("z", "exit 2")])
    assert "[blocked]" in statuses
    assert "[interrupted]" in statuses
    assert "[exit 2]" in statuses


def test_multiline_command_collapsed_to_one_line():
    out = _render_command_record([("first line\nsecond line", "exit 0")])
    body = out.splitlines()[1]
    assert "\n" not in body
    assert "first line second line" in body


async def test_forced_closing_report_uses_no_tools(monkeypatch):
    r = _runner()
    captured: dict = {}

    async def fake_complete(messages, tools, source="orchestrator"):
        captured["tools"] = tools
        captured["source"] = source
        captured["last"] = messages[-1]["content"]
        return {"content": "Did recon, found an open port, exploitation left."}

    monkeypatch.setattr(r, "_complete", fake_complete)
    out = await r._forced_closing_report([{"role": "user", "content": "start"}], "recon")
    assert captured["tools"] == []
    assert captured["source"] == "recon"
    assert "Summarise" in captured["last"]
    assert out == "Did recon, found an open port, exploitation left."


def test_select_playbooks_by_objective():
    r = _runner("network")
    chosen, unknown = r._select_playbooks("Enumerate SMB shares on 10.0.0.5", None)
    assert unknown == []
    assert any(s.name == "SMB and Windows service enumeration" for s in chosen)


def test_select_playbooks_forced_names_first_and_unknown():
    r = _runner("network")
    chosen, unknown = r._select_playbooks(
        "Test the login form for SQL injection",
        ["Cross-site scripting testing", "No Such Playbook"],
    )
    names = [s.name for s in chosen]
    assert names[0] == "Cross-site scripting testing"
    assert "SQL injection testing" in names
    assert unknown == ["No Such Playbook"]


def test_select_playbooks_no_match_returns_empty():
    r = _runner()
    chosen, unknown = r._select_playbooks("order more printer paper for the office", None)
    assert chosen == []
    assert unknown == []


def test_select_playbooks_dedupes_forced_and_selected():
    r = _runner("network")
    chosen, _ = r._select_playbooks(
        "Test the login form for SQL injection", ["SQL injection testing"])
    names = [s.name for s in chosen]
    assert names.count("SQL injection testing") == 1


def test_list_skills_filtered_to_kind():
    r = _runner("code")
    out = r._list_skills()
    assert out["kind"] == "code"
    names = {s["name"] for s in out["skills"]}
    assert "Secrets and credentials in source code" in names
    assert "SQL injection testing" not in names
    for row in out["skills"]:
        assert set(row) == {"name", "description", "kinds"}
        assert "code" in row["kinds"]


async def test_plan_raises_report_cap_and_appends_command_record(monkeypatch):
    r = _runner()
    captured: dict = {}

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def fake_drain(run_id):
        return []

    async def fake_complete(messages, tools):
        captured["messages"] = messages
        return {"content": "ok", "tool_calls": []}

    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_event", noop)
    monkeypatch.setattr(r, "_complete", fake_complete)
    monkeypatch.setattr(runner_mod.steer, "drain_steer", fake_drain)

    r._executor_reports = [{"agent": "recon", "report": {
        "summary": "x" * 5000,
        "commands_record": "Commands the executor ran (engine record):\n- [exit 0] id",
    }}]
    await r._plan({"messages": [], "steps": 0})

    texts = [m["content"] for m in captured["messages"]]
    exec_msg = next(t for t in texts if t.startswith("[Executor recon finished]"))
    assert "- [exit 0] id" in exec_msg
    assert '"commands_record"' not in exec_msg
    assert "x" * 3000 in exec_msg
    assert "x" * 4001 not in exec_msg


def test_forced_playbooks_ignore_thresholds_and_target_filter():
    r = _runner("network")
    r.targets = ["http://localhost:8081"]
    chosen, unknown = r._select_playbooks(
        "Look at http://localhost:8081/", ["Passive OSINT and subdomain enumeration"])
    assert [s.name for s in chosen] == ["Passive OSINT and subdomain enumeration"]
    assert unknown == []


def test_select_playbooks_uses_session_targets_for_the_private_filter():
    r = _runner("network")
    r.targets = ["10.0.0.5"]
    chosen, _ = r._select_playbooks("Enumerate subdomains and dns records passively", None)
    assert all(s.name != "Passive OSINT and subdomain enumeration" for s in chosen)
