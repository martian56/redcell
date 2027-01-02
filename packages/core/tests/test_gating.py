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
