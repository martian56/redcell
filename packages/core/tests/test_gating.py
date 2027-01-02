from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core import events as events_bus
from redcell_core.bus import interception_channel
from redcell_core.engine.run import gating as gating_mod
from redcell_core.signing import signed


class _FakeBus:
    def __init__(self, messages: list[str] | None = None) -> None:
        self.messages = list(messages or [])

    async def subscribe(self, channel: str):
        for msg in self.messages:
            yield msg


class _StubGate(gating_mod.GatingMixin):
    def __init__(self, mode: str = "rules", timeout: float = 0.05, messages: list[str] | None = None) -> None:
        self.run_id = "run-1"
        self.session_id = "sess-1"
        self._interception_mode = mode
        self._interception_timeout = timeout
        self.bus = _FakeBus(messages)
        self.logged: list[tuple[str, str, str]] = []

    async def _event(self, source: str, kind: str, text: str) -> None:
        self.logged.append((source, kind, text))


@asynccontextmanager
async def _fake_scope():
    yield SimpleNamespace()


def _install_fakes(monkeypatch, *, mode: str, rules: list | None = None, messages: list[str] | None = None):
    state = {"session_gets": 0, "rule_lists": 0, "created": [], "decided": [], "emitted": []}

    async def fake_get_session(_s, _sid):
        state["session_gets"] += 1
        return SimpleNamespace(name="Acme web", interception_mode=mode)

    async def fake_list_rules(_s, _sid):
        state["rule_lists"] += 1
        return list(rules or [])

    async def fake_create_event(_s, data):
        state["created"].append(dict(data))
        return SimpleNamespace(id=data["id"])

    async def fake_decide_event(_s, event_id, status, decided_by, *, only_pending=False):
        state["decided"].append((event_id, status, decided_by, only_pending))

    async def fake_emit(bus, run_id, source, kind, text):
        state["emitted"].append((run_id, source, kind, text))

    async def fake_timer(_s, _rid):
        return None

    async def fake_notify(_s, **_kwargs):
        return None

    async def not_approved(_run_id, _tool_name):
        return False

    monkeypatch.setattr(gating_mod, "session_scope", _fake_scope)
    monkeypatch.setattr(gating_mod.repo_ids, "new_id", lambda prefix: f"{prefix}-1")
    monkeypatch.setattr(gating_mod.runs_repo, "pause_timer", fake_timer)
    monkeypatch.setattr(gating_mod.runs_repo, "resume_timer", fake_timer)
    monkeypatch.setattr(gating_mod.notifications_repo, "notify", fake_notify)
    monkeypatch.setattr(gating_mod.steer, "is_tool_approved_for_run", not_approved)
    monkeypatch.setattr(gating_mod.sessions_repo, "get", fake_get_session)
    monkeypatch.setattr(gating_mod.interceptions_repo, "list_rules", fake_list_rules)
    monkeypatch.setattr(gating_mod.interceptions_repo, "create_event", fake_create_event)
    monkeypatch.setattr(gating_mod.interceptions_repo, "decide_event", fake_decide_event)
    monkeypatch.setattr(events_bus, "emit", fake_emit)
    return state


def _rule(pattern: str, pattern_type: str = "literal", action: str = "deny",
          tool_filter: str | None = None, rule_id: str = "ir-1"):
    return SimpleNamespace(
        id=rule_id,
        pattern=pattern,
        pattern_type=pattern_type,
        action=action,
        tool_filter=tool_filter,
    )


@pytest.mark.asyncio
async def test_autonomous_mode_skips_rule_lookup(monkeypatch):
    state = _install_fakes(monkeypatch, mode="autonomous", rules=[_rule("nmap", "prefix", "deny")])
    gate = _StubGate(mode="autonomous")

    assert await gate._intercept_tool("shell_exec", {"command": "nmap 10.0.0.1"}) is None
    assert state["rule_lists"] == 0
    assert state["created"] == []


@pytest.mark.asyncio
async def test_switch_from_autonomous_to_rules_applies_to_the_next_call(monkeypatch):
    _install_fakes(monkeypatch, mode="rules", rules=[_rule("nmap", "prefix", "deny")])
    gate = _StubGate(mode="autonomous")

    result = await gate._intercept_tool("shell_exec", {"command": "nmap 10.0.0.1"})
    assert result == {"error": "tool call 'shell_exec' denied by interception rule"}
    assert gate._interception_mode == "rules"


@pytest.mark.asyncio
async def test_refreshed_autonomous_mode_allows_call(monkeypatch):
    state = _install_fakes(monkeypatch, mode="autonomous", rules=[_rule("nmap", "prefix", "deny")])
    gate = _StubGate(mode="rules")

    assert await gate._intercept_tool("shell_exec", {"command": "nmap 10.0.0.1"}) is None
    assert gate._interception_mode == "autonomous"
    assert state["session_gets"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("pattern", "arguments", "blocked"),
    [
        ("nmap", {"command": "nmap -sV 10.0.0.1"}, True),
        ("nmap", {"command": "  nmap -sV 10.0.0.1"}, True),
        ("  nmap", {"command": "  nmap -sV 10.0.0.1"}, True),
        ("nmap", {"command": "echo nmap"}, False),
        ("", {"command": "ls -la"}, False),
        ("{", {"command": "ls -la"}, False),
    ],
)
async def test_prefix_rule_matches_argument_values(monkeypatch, pattern, arguments, blocked):
    _install_fakes(monkeypatch, mode="rules", rules=[_rule(pattern, "prefix", "deny")])
    gate = _StubGate(mode="rules")

    result = await gate._intercept_tool("shell_exec", arguments)
    if blocked:
        assert result == {"error": "tool call 'shell_exec' denied by interception rule"}
    else:
        assert result is None


@pytest.mark.asyncio
async def test_rule_tool_filter_and_allow_action(monkeypatch):
    rules = [
        _rule("nmap", "prefix", "deny", tool_filter="delegate", rule_id="ir-1"),
        _rule("nmap", "prefix", "allow", tool_filter="shell_exec", rule_id="ir-2"),
    ]
    state = _install_fakes(monkeypatch, mode="rules", rules=rules)
    gate = _StubGate(mode="rules")

    assert await gate._intercept_tool("shell_exec", {"command": "nmap 10.0.0.1"}) is None
    assert state["created"] == []


@pytest.mark.asyncio
async def test_invalid_regex_rule_is_skipped_and_later_rule_applies(monkeypatch):
    rules = [
        _rule("rm -rf (/", "regex", "allow", rule_id="ir-bad"),
        _rule(r"rm\s+-rf", "regex", "deny", rule_id="ir-good"),
    ]
    _install_fakes(monkeypatch, mode="rules", rules=rules)
    gate = _StubGate(mode="rules")

    result = await gate._intercept_tool("shell_exec", {"command": "rm -rf /tmp/x"})
    assert result == {"error": "tool call 'shell_exec' denied by interception rule"}


@pytest.mark.asyncio
async def test_pause_rule_waits_for_operator_denial(monkeypatch):
    channel = interception_channel("ie-1")
    payload = json.dumps(signed(channel, {"status": "denied"}))
    state = _install_fakes(monkeypatch, mode="rules", rules=[_rule("sqlmap", "literal", "pause", rule_id="ir-pause")])
    gate = _StubGate(mode="rules", messages=[payload])

    result = await gate._intercept_tool("shell_exec", {"command": "sqlmap -u http://example.test"}, agent_id="ag-1")
    assert result == {"error": "tool call 'shell_exec' denied by operator"}
    assert len(state["created"]) == 1
    assert state["created"][0]["rule_id"] == "ir-pause"
    assert state["created"][0]["agent_id"] == "ag-1"
    assert state["emitted"][0][1:3] == ("interception", "pending")


@pytest.mark.asyncio
async def test_supervised_timeout_denies_the_call(monkeypatch):
    state = _install_fakes(monkeypatch, mode="supervised")
    gate = _StubGate(mode="supervised", timeout=0.01)

    async def stall(_event_id: str, ready=None) -> str:
        import asyncio
        ready.set()
        await asyncio.sleep(1.0)
        return "denied"

    monkeypatch.setattr(gate, "_await_interception_decision", stall)
    result = await gate._intercept_tool("shell_exec", {"command": "id"})
    assert result == {"error": "tool call 'shell_exec' was not approved in time and did not run"}
    assert state["decided"] == [("ie-1", "denied", "timeout", True)]
    assert gate.logged[-1] == ("orchestrator", "steer",
                               "no answer in time for shell_exec; the call was denied and did not run")


@pytest.mark.asyncio
async def test_a_wait_that_ends_without_a_decision_denies_the_call(monkeypatch):
    state = _install_fakes(monkeypatch, mode="supervised")
    gate = _StubGate(mode="supervised", timeout=5, messages=[])

    result = await gate._intercept_tool("shell_exec", {"command": "id"})
    assert result == {"error": "tool call 'shell_exec' was not approved in time and did not run"}
    assert state["decided"] == [("ie-1", "denied", "timeout", True)]


@pytest.mark.asyncio
async def test_await_decision_ignores_bad_json_invalid_sig_and_wrong_status():
    channel = interception_channel("ie-42")
    messages = [
        "{not json",
        json.dumps({"status": "denied"}),
        json.dumps(signed(interception_channel("ie-other"), {"status": "denied"})),
        json.dumps(signed(channel, {"status": "pending"})),
        json.dumps(signed(channel, {"status": "approved"})),
    ]
    gate = _StubGate(mode="supervised", messages=messages)

    assert await gate._await_interception_decision("ie-42") == "approved"


class _ReadyAwareBus:
    def __init__(self, messages: list[str] | None = None) -> None:
        self.messages = list(messages or [])
        self.received_ready = None

    async def subscribe(self, channel: str, ready=None):
        self.received_ready = ready
        if ready is not None:
            ready.set()
        for msg in self.messages:
            yield msg


@pytest.mark.asyncio
async def test_rules_mode_allows_when_no_rule_matches(monkeypatch):
    rules = [_rule("sqlmap", "literal", "deny"), _rule("nmap", "prefix", "pause", tool_filter="delegate")]
    state = _install_fakes(monkeypatch, mode="rules", rules=rules)
    gate = _StubGate(mode="rules")

    assert await gate._intercept_tool("shell_exec", {"command": "ls -la"}) is None
    assert state["rule_lists"] == 1
    assert state["created"] == []


@pytest.mark.asyncio
async def test_rules_mode_literal_allow_skips_prompt_and_pause_approval_succeeds(monkeypatch):
    allow_state = _install_fakes(monkeypatch, mode="rules", rules=[_rule("whoami", "literal", "allow")])
    gate = _StubGate(mode="rules")
    assert await gate._intercept_tool("shell_exec", {"command": "whoami"}) is None
    assert allow_state["created"] == []

    channel = interception_channel("ie-1")
    payload = json.dumps(signed(channel, {"status": "approved"}))
    pause_state = _install_fakes(
        monkeypatch, mode="rules", rules=[_rule("sqlmap", "literal", "pause", rule_id="ir-lit-pause")],
        messages=[payload],
    )
    gate = _StubGate(mode="rules", messages=[payload])
    assert await gate._intercept_tool("shell_exec", {"command": "sqlmap -u http://example.test"}) is None
    assert len(pause_state["created"]) == 1
    assert pause_state["created"][0]["rule_id"] == "ir-lit-pause"
    assert pause_state["decided"] == []


@pytest.mark.asyncio
async def test_rules_mode_first_match_wins_and_no_tool_filter_matches_any(monkeypatch):
    rules = [
        _rule("curl", "literal", "allow", tool_filter=None, rule_id="ir-allow"),
        _rule("curl", "literal", "deny", tool_filter="shell_exec", rule_id="ir-deny"),
    ]
    state = _install_fakes(monkeypatch, mode="rules", rules=rules)
    gate = _StubGate(mode="rules")

    assert await gate._intercept_tool("shell_exec", {"command": "curl http://example.test"}) is None
    assert state["created"] == []

    rules = [
        _rule("curl", "literal", "pause", tool_filter=None, rule_id="ir-pause"),
        _rule("curl", "literal", "deny", tool_filter="shell_exec", rule_id="ir-deny"),
    ]
    channel = interception_channel("ie-1")
    payload = json.dumps(signed(channel, {"status": "approved"}))
    state = _install_fakes(monkeypatch, mode="rules", rules=rules, messages=[payload])
    gate = _StubGate(mode="rules", messages=[payload])

    assert await gate._intercept_tool("shell_exec", {"command": "curl http://example.test"}) is None
    assert state["created"][0]["rule_id"] == "ir-pause"


@pytest.mark.asyncio
async def test_rules_mode_regex_allow_and_pause(monkeypatch):
    allow_state = _install_fakes(monkeypatch, mode="rules", rules=[_rule(r"curl\s+-s", "regex", "allow")])
    gate = _StubGate(mode="rules")
    assert await gate._intercept_tool("shell_exec", {"command": "curl -s http://example.test"}) is None
    assert allow_state["created"] == []

    channel = interception_channel("ie-1")
    payload = json.dumps(signed(channel, {"status": "denied"}))
    pause_state = _install_fakes(
        monkeypatch, mode="rules", rules=[_rule(r"curl\s+-X\s+POST", "regex", "pause", rule_id="ir-re-pause")],
        messages=[payload],
    )
    gate = _StubGate(mode="rules", messages=[payload])
    result = await gate._intercept_tool("shell_exec", {"command": "curl -X POST http://example.test"})
    assert result == {"error": "tool call 'shell_exec' denied by operator"}
    assert pause_state["created"][0]["rule_id"] == "ir-re-pause"


@pytest.mark.asyncio
async def test_missing_session_id_or_row_keeps_cached_mode(monkeypatch):
    state = _install_fakes(monkeypatch, mode="rules", rules=[_rule("nmap", "prefix", "deny")])
    gate = _StubGate(mode="autonomous")
    gate.session_id = ""
    assert await gate._intercept_tool("shell_exec", {"command": "nmap 10.0.0.1"}) is None
    assert state["session_gets"] == 0
    assert state["rule_lists"] == 0

    async def missing_session(_s, _sid):
        state["session_gets"] += 1
        return None

    monkeypatch.setattr(gating_mod.sessions_repo, "get", missing_session)
    gate = _StubGate(mode="rules")
    result = await gate._intercept_tool("shell_exec", {"command": "nmap 10.0.0.1"})
    assert result == {"error": "tool call 'shell_exec' denied by interception rule"}
    assert state["session_gets"] == 1


@pytest.mark.asyncio
async def test_preapproved_tool_in_steer_skips_prompt_and_caches_locally(monkeypatch):
    state = _install_fakes(monkeypatch, mode="supervised")
    checks = 0

    async def already_approved(run_id, tool_name):
        nonlocal checks
        checks += 1
        return (run_id, tool_name) == ("run-1", "shell_exec")

    monkeypatch.setattr(gating_mod.steer, "is_tool_approved_for_run", already_approved)
    gate = _StubGate(mode="supervised")

    assert await gate._intercept_tool("shell_exec", {"command": "id"}) is None
    assert await gate._intercept_tool("shell_exec", {"command": "whoami"}) is None
    assert checks == 1
    assert state["created"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("cleanup_fails", [False, True])
async def test_cancel_after_event_created_denies_as_system_and_resumes_timer(monkeypatch, cleanup_fails):
    import asyncio

    state = _install_fakes(monkeypatch, mode="supervised")
    timer_calls = []
    started = asyncio.Event()

    async def record_pause(_s, rid):
        timer_calls.append(("pause", rid))

    async def record_resume(_s, rid):
        timer_calls.append(("resume", rid))

    async def create_and_signal(_s, data):
        state["created"].append(dict(data))
        started.set()
        return SimpleNamespace(id=data["id"])

    async def decide_event(_s, event_id, status, decided_by, *, only_pending=False):
        state["decided"].append((event_id, status, decided_by, only_pending))
        if cleanup_fails:
            raise RuntimeError("db unavailable")

    async def stall(_event_id: str, ready=None) -> str:
        if ready is not None:
            ready.set()
        await asyncio.sleep(10.0)
        return "approved"

    monkeypatch.setattr(gating_mod.runs_repo, "pause_timer", record_pause)
    monkeypatch.setattr(gating_mod.runs_repo, "resume_timer", record_resume)
    monkeypatch.setattr(gating_mod.interceptions_repo, "create_event", create_and_signal)
    monkeypatch.setattr(gating_mod.interceptions_repo, "decide_event", decide_event)

    gate = _StubGate(mode="supervised", timeout=10.0)
    monkeypatch.setattr(gate, "_await_interception_decision", stall)

    task = asyncio.create_task(gate._intercept_tool("shell_exec", {"command": "id"}))
    await asyncio.wait_for(started.wait(), 2)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert state["decided"] == [("ie-1", "denied", "system", True)]
    assert timer_calls == [("pause", "run-1"), ("resume", "run-1")]
    assert gate._approval_wait_count == 0


@pytest.mark.asyncio
async def test_timeout_logs_auto_approve_in_supervised_and_rules_pause(monkeypatch):
    import asyncio

    for mode, rules in [("supervised", []), ("rules", [_rule("sqlmap", "literal", "pause")])]:
        state = _install_fakes(monkeypatch, mode=mode, rules=rules)
        gate = _StubGate(mode=mode, timeout=0.01)

        async def stall(_event_id: str, ready=None) -> str:
            ready.set()
            await asyncio.sleep(1.0)
            return "denied"

        monkeypatch.setattr(gate, "_await_interception_decision", stall)
        assert await gate._intercept_tool("shell_exec", {"command": "sqlmap -u http://example.test"}) is None
        assert state["decided"] == [("ie-1", "approved", "timeout", True)]
        assert any("interception timeout for shell_exec; auto-approving" in text for _, _, text in gate.logged)


@pytest.mark.asyncio
async def test_denied_with_approve_tool_for_run_flag_does_not_grant_future_calls(monkeypatch):
    channel = interception_channel("ie-1")
    payload = json.dumps(signed(channel, {"status": "denied", "approveToolForRun": True}))
    state = _install_fakes(monkeypatch, mode="supervised")
    gate = _StubGate(mode="supervised", messages=[payload])

    assert await gate._intercept_tool("shell_exec", {"command": "id"}) == {
        "error": "tool call 'shell_exec' denied by operator"
    }
    assert not getattr(gate, "_approved_run_events", set())
    assert not getattr(gate, "_approved_tools_for_run", set())

    assert await gate._intercept_tool("shell_exec", {"command": "whoami"}) == {
        "error": "tool call 'shell_exec' denied by operator"
    }
    assert len(state["created"]) == 2


@pytest.mark.asyncio
async def test_await_decision_passes_ready_when_supported_and_sets_it_on_fallback():
    import asyncio

    channel = interception_channel("ie-7")
    payload = json.dumps(signed(channel, {"status": "approved", "approveToolForRun": True}))

    ready_bus = _ReadyAwareBus([payload])
    gate = _StubGate(mode="supervised")
    gate.bus = ready_bus
    ready = asyncio.Event()
    assert await gate._await_interception_decision("ie-7", ready=ready) == "approved"
    assert ready_bus.received_ready is ready
    assert ready.is_set()
    assert "ie-7" in gate._approved_run_events

    gate_fallback = _StubGate(mode="supervised", messages=[payload])
    ready_fallback = asyncio.Event()
    assert await gate_fallback._await_interception_decision("ie-7", ready=ready_fallback) == "approved"
    assert ready_fallback.is_set()


@pytest.mark.asyncio
async def test_await_decision_returns_approved_when_stream_ends_without_decision():
    gate = _StubGate(mode="supervised", messages=[json.dumps({"status": "denied"}), "{invalid"])
    assert await gate._await_interception_decision("ie-99") == "approved"


@pytest.mark.asyncio
async def test_notify_and_timer_errors_do_not_block_approval(monkeypatch):
    channel = interception_channel("ie-1")
    payload = json.dumps(signed(channel, {"status": "approved"}))
    _install_fakes(monkeypatch, mode="supervised")

    async def broken_notify(_s, **_kwargs):
        raise RuntimeError("notification db error")

    async def broken_timer(_s, _rid):
        raise RuntimeError("timer db error")

    monkeypatch.setattr(gating_mod.notifications_repo, "notify", broken_notify)
    monkeypatch.setattr(gating_mod.runs_repo, "pause_timer", broken_timer)
    monkeypatch.setattr(gating_mod.runs_repo, "resume_timer", broken_timer)

    gate = _StubGate(mode="supervised", messages=[payload])
    assert await gate._intercept_tool("shell_exec", {"command": "id"}) is None
    assert gate._approval_timer_paused is None


def test_approval_summary_selects_key_collapses_whitespace_and_truncates():
    long_cmd = "nmap  -sV\n" + ("a" * 200)
    summary = gating_mod._approval_summary("shell_exec", {"command": long_cmd, "url": "http://ignored"})
    assert summary.startswith("shell_exec: nmap -sV ")
    assert len(summary.removeprefix("shell_exec: ")) == 120

    assert gating_mod._approval_summary("scan", {"command": "   ", "port": 443}) == "scan: 443"
    assert gating_mod._approval_summary("noop", {"command": "", "other": "val"}) == "noop"
