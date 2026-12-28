"""Engagement modes in the runner: tool gates, constraints in every context, raising the mode
only on an operator yes, run_facts, refused reverse shells and the closing summary (issue #411)."""

import asyncio
import json

from redcell_core import events as events_mod
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.engagement import FULL, NO_EXPLOIT, READ_ONLY, EngagementMode, clear_run_mode, run_mode
from redcell_core.engine.listeners import ListenerManager
from redcell_core.engine.runner import LiveRunner, _decision_outcome
from redcell_core.engine.tools import ORCHESTRATOR_TOOLS
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import ids
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo


def _runner(mode: str = FULL, instruction: str | None = None) -> LiveRunner:
    r = LiveRunner(object(), ids.new_id("run-roe"))
    r.instruction = instruction
    r.kind = "general"
    if mode != FULL:
        r._apply_engagement(EngagementMode(mode, "Read-only", "run instruction"))
    return r


def _capture(monkeypatch, r: LiveRunner) -> list[tuple[str, str, str]]:
    seen: list[tuple[str, str, str]] = []

    async def fake_event(source, typ, text):
        seen.append((source, typ, text))

    monkeypatch.setattr(r, "_event", fake_event)
    return seen


async def test_orchestrator_foothold_tools_blocked_in_restricted_modes(monkeypatch):
    for mode in (READ_ONLY, NO_EXPLOIT):
        r = _runner(mode)
        seen = _capture(monkeypatch, r)
        for name, args in (("start_listener", {"port": 4444}), ("open_pivot", {"shellId": "sh1"}),
                           ("shell_exec", {"shellId": "sh1", "command": "id"})):
            res = await r._dispatch(name, args)
            assert res["blocked"] is True
            assert res["error"].startswith(f"blocked by the operator's engagement mode ({mode})")
            assert "request_mode_change" in res["error"]
            assert _decision_outcome(res) == "blocked"
        assert r._blocked_actions == 3
        assert sum(1 for _, typ, text in seen if typ == "steer" and "blocked by engagement mode" in text) == 3


async def test_orchestrator_foothold_tools_pass_in_full_mode(monkeypatch):
    r = _runner()
    calls = []

    async def fake_shell_exec(args, source="orchestrator"):
        calls.append(args)
        return {"output": "uid=0", "exitCode": 0, "timedOut": False}

    monkeypatch.setattr(r, "_shell_exec", fake_shell_exec)
    res = await r._dispatch("shell_exec", {"shellId": "sh1", "command": "id"})
    assert res["output"] == "uid=0"
    assert calls and r._blocked_actions == 0


def test_request_mode_change_offered_only_in_restricted_modes():
    def names(tools):
        return {t["function"]["name"] for t in tools}

    assert "request_mode_change" not in names(_runner()._orchestrator_tools(ORCHESTRATOR_TOOLS))
    assert "run_facts" in names(_runner()._orchestrator_tools(ORCHESTRATOR_TOOLS))
    assert "request_mode_change" in names(_runner(READ_ONLY)._orchestrator_tools(ORCHESTRATOR_TOOLS))


def test_orchestrator_preamble_carries_constraints_only_when_restricted():
    instruction = "Test search and login. Read-only: do not change data or run destructive commands."
    full = _runner(FULL, instruction)._orchestrator_preamble()
    assert len(full) == 3
    assert all("HARD CONSTRAINTS" not in m["content"] for m in full)
    assert "start_listener with a port" in full[0]["content"]

    r = _runner(READ_ONLY, instruction)
    r.roe = "No DoS."
    msgs = r._orchestrator_preamble()
    assert len(msgs) == 4
    block = msgs[3]["content"]
    assert msgs[3]["role"] == "system"
    assert "HARD CONSTRAINTS" in block and "verbatim: " + instruction in block
    assert "Rules of engagement, verbatim: No DoS." in block
    system = msgs[0]["content"]
    assert "Then CHAIN" not in system
    assert "any capability" not in system
    assert "start_listener with a port" not in system
    assert "run_facts" in system


async def _preamble(monkeypatch, r: LiveRunner):
    async def empty():
        return ""

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(r, "_available_tools", empty)
    monkeypatch.setattr(r, "_delegate_context", empty)
    monkeypatch.setattr(r, "_event", noop)
    return await r._executor_preamble("web", "test the search box", [])


async def test_executor_preamble_carries_constraints_only_when_restricted(monkeypatch):
    full = await _preamble(monkeypatch, _runner(FULL, "Read-only: do not change data."))
    assert all("HARD CONSTRAINTS" not in m["content"] for m in full)
    msgs = await _preamble(monkeypatch, _runner(NO_EXPLOIT, "Do not exploit the login."))
    block = next(m["content"] for m in msgs if "HARD CONSTRAINTS" in m["content"])
    assert "Do not exploit the login." in block
    assert "say so in your report" in block
    assert msgs[-1]["content"].endswith("Start.")


async def test_executors_are_told_the_limits_of_the_run_instruction(monkeypatch):
    msgs = await _preamble(monkeypatch, _runner(FULL, "Look only at /src/csrf."))
    assert any("instructions for the whole run: Look only at /src/csrf." in m["content"] for m in msgs)
    msgs = await _preamble(monkeypatch, _runner(FULL))
    assert all("instructions for the whole run" not in m["content"] for m in msgs)


def _record_decisions(monkeypatch, r: LiveRunner):
    closed: list[dict] = []

    async def fake_open(agent, tool, args, **kw):
        return f"dec-{tool}-{len(closed)}"

    async def fake_close(decision_id, result, *, outcome=None):
        closed.append({"id": decision_id, "result": result, "outcome": outcome or _decision_outcome(result)})

    monkeypatch.setattr(r, "_decision_open", fake_open)
    monkeypatch.setattr(r, "_decision_close", fake_close)
    return closed


def _drive_executor(monkeypatch, r: LiveRunner, calls: list[dict]):
    replies = [{"content": "", "tool_calls": calls + [
        {"id": "rep", "name": "report", "arguments": json.dumps({"summary": "done"})}]}]

    async def fake_complete(messages, tools, source="orchestrator"):
        return replies.pop(0)

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def empty():
        return ""

    monkeypatch.setattr(r, "_complete", fake_complete)
    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_available_tools", empty)
    monkeypatch.setattr(r, "_delegate_context", empty)


async def test_executor_gates_in_read_only(monkeypatch):
    r = _runner(READ_ONLY)
    seen = _capture(monkeypatch, r)
    closed = _record_decisions(monkeypatch, r)
    executed = []

    async def fake_exec(command, on_output=None):
        executed.append(command)
        raise AssertionError("a blocked command reached the backend")

    async def fake_scope_block(command):
        return None

    async def fake_shell_exec(args, source="orchestrator"):
        raise AssertionError("shell_exec reached the foothold")

    async def fake_toolset(name, args):
        raise AssertionError("msf_run reached Metasploit")

    monkeypatch.setattr(r, "_exec", fake_exec)
    monkeypatch.setattr(r, "_command_scope_block", fake_scope_block)
    monkeypatch.setattr(r, "_shell_exec", fake_shell_exec)
    monkeypatch.setattr(r, "_dispatch_toolset", fake_toolset)
    _drive_executor(monkeypatch, r, [
        {"id": "c1", "name": "run_command", "arguments": json.dumps({"command": "nc -lvnp 4444"})},
        {"id": "c2", "name": "run_command",
         "arguments": json.dumps({"command": "sqlmap -u 'http://t/?id=1' -T users --dump"})},
        {"id": "c3", "name": "shell_exec", "arguments": json.dumps({"shellId": "sh1", "command": "id"})},
        {"id": "c4", "name": "msf_run", "arguments": json.dumps({"module": "exploit/multi/http/x"})},
    ])
    out = await r._delegate("web", "test the search box")
    assert executed == []
    assert r._blocked_actions == 4
    blocked = [c for c in closed if c["outcome"] == "blocked"]
    assert len(blocked) == 4
    assert all(str(c["result"]).startswith("blocked by the operator's engagement mode (read_only)") for c in blocked)
    assert out["commands_record"].count("[blocked]") == 3
    assert sum(1 for _, _, text in seen if "blocked by engagement mode" in text) == 4


async def test_executor_recon_and_full_mode_pass_the_gate(monkeypatch):
    from redcell_core.engine.execution import ExecResult

    for mode, command in ((READ_ONLY, "curl -s http://t/"), (FULL, "nc -lvnp 4444")):
        r = _runner(mode)
        _capture(monkeypatch, r)
        _record_decisions(monkeypatch, r)
        executed = []

        async def fake_exec(cmd, on_output=None, executed=executed):
            executed.append(cmd)
            return ExecResult(exit_code=0, output="ok")

        async def nothing(*a, **k):
            return None

        monkeypatch.setattr(r, "_exec", fake_exec)
        monkeypatch.setattr(r, "_command_scope_block", nothing)
        monkeypatch.setattr(r, "_record_coverage_for_command", nothing)
        monkeypatch.setattr(r, "_capture_traffic", nothing)
        _drive_executor(monkeypatch, r, [
            {"id": "c1", "name": "run_command", "arguments": json.dumps({"command": command})}])
        await r._delegate("web", "probe")
        assert executed == [command]
        assert r._blocked_actions == 0


async def test_mode_raises_only_on_an_affirmative_reply(monkeypatch):
    for reply, raised in (("Allow", True), ("yes, go ahead", True), ("Keep the current mode", False),
                          ("no", False), (None, False), ("yes but not the database", False)):
        r = _runner(READ_ONLY)
        seen = _capture(monkeypatch, r)
        asked = []

        async def fake_ask(question, options, reply=reply, asked=asked):
            asked.append((question, options))
            return reply

        monkeypatch.setattr(r, "_ask_operator", fake_ask)
        res = await r._dispatch("request_mode_change", {"mode": "no_exploit", "reason": "need one proof"})
        assert len(asked) == 1 and asked[0][1] == ["Allow", "Keep the current mode"]
        assert "need one proof" in asked[0][0]
        assert res["approved"] is raised
        assert r._engagement_mode == (NO_EXPLOIT if raised else READ_ONLY)
        assert run_mode(r.run_id) == r._engagement_mode
        if raised:
            assert any("raised from read_only to no_exploit" in text for _, _, text in seen)
            assert "HARD CONSTRAINTS" in res["constraints"]


async def test_mode_change_to_full_and_non_raises(monkeypatch):
    r = _runner(NO_EXPLOIT)
    _capture(monkeypatch, r)

    async def fail_ask(question, options):
        raise AssertionError("asked the operator for a non-raise")

    monkeypatch.setattr(r, "_ask_operator", fail_ask)
    res = await r._request_mode_change({"mode": "read_only", "reason": "x"})
    assert res["approved"] is False and r._engagement_mode == NO_EXPLOIT
    assert "error" in await r._request_mode_change({"mode": "bogus", "reason": "x"})
    assert "error" in await r._request_mode_change({"mode": "full", "reason": ""})

    async def yes(question, options):
        return "Allow"

    monkeypatch.setattr(r, "_ask_operator", yes)
    res = await r._request_mode_change({"mode": "full", "reason": "operator wants a shell"})
    assert res["approved"] is True and r._engagement_mode == FULL
    assert "constraints" not in res
    assert r._engagement_constraints() == ""
    clear_run_mode(r.run_id)


async def test_access_reminder_follows_executor_reports(monkeypatch):
    for mode, expected in ((READ_ONLY, True), (FULL, False)):
        r = _runner(mode)
        captured = {}

        async def noop(*a, **k):
            return None

        async def not_stopped():
            return False

        async def no_steer(run_id):
            return []

        async def fake_complete(messages, tools, captured=captured):
            captured["messages"] = messages
            return {"content": "ok", "tool_calls": []}

        monkeypatch.setattr(r, "_gate", noop)
        monkeypatch.setattr(r, "_stopped", not_stopped)
        monkeypatch.setattr(r, "_event", noop)
        monkeypatch.setattr(r, "_stall_nudge", noop)
        monkeypatch.setattr(r, "_complete", fake_complete)
        monkeypatch.setattr(runner_mod.steer, "drain_steer", no_steer)
        r._executor_reports = [{"agent": "web", "report": {"summary": "caught a reverse shell as www-data"}}]
        await r._plan({"messages": [], "steps": 0})
        texts = [m["content"] for m in captured["messages"]]
        assert any("[REDCELL engagement reminder]" in t for t in texts) is expected
        clear_run_mode(r.run_id)


async def test_access_reminder_on_await_executors(monkeypatch):
    for mode, expected in ((NO_EXPLOIT, True), (FULL, False)):
        r = _runner(mode)

        async def reports():
            return {"executor_reports": [{"agent": "web", "report": {"summary": "got RCE, uid=33(www-data)"}}]}

        monkeypatch.setattr(r, "_await_executors", reports)
        out = await r._dispatch("await_executors", {})
        assert ("engagement_reminder" in out) is expected
        if expected:
            assert "HARD CONSTRAINTS" in out["engagement_reminder"]
        clear_run_mode(r.run_id)


async def test_finish_posts_the_summary_once(monkeypatch):
    r = _runner()
    _capture(monkeypatch, r)
    posted = []

    async def fake_msg(text):
        posted.append(text)
        r._last_chat_text = text
        return {"sent": True}

    async def no_wait():
        return {}

    monkeypatch.setattr(r, "_message_operator", fake_msg)
    monkeypatch.setattr(r, "_await_executors", no_wait)
    res = await r._dispatch("finish", {"summary": "Found SQLi in /search (high). No shells were opened."})
    assert res == {"ok": True}
    assert posted == ["Found SQLi in /search (high). No shells were opened."]

    r2 = _runner()
    _capture(monkeypatch, r2)
    posted2 = []

    async def fake_msg2(text):
        posted2.append(text)
        return {"sent": True}

    monkeypatch.setattr(r2, "_message_operator", fake_msg2)
    monkeypatch.setattr(r2, "_await_executors", no_wait)
    r2._last_chat_text = "Summary:  all done."
    await r2._dispatch("finish", {"summary": "Summary: all done."})
    assert posted2 == []
    await r2._dispatch("finish", {"summary": ""})
    assert posted2 == []


async def test_finish_deferred_posts_nothing(monkeypatch):
    r = _runner()
    _capture(monkeypatch, r)
    r._plan_tasks = [{"id": "t1", "title": "x", "status": "pending"}]
    posted = []

    async def fake_msg(text):
        posted.append(text)
        return {"sent": True}

    monkeypatch.setattr(r, "_message_operator", fake_msg)
    res = await r._dispatch("finish", {"summary": "done"})
    assert res.get("finish_deferred") is True
    assert posted == []


async def _session_with_run(name: str):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
        ses.active_run_id = run.id
        return ses.id, run.id


async def test_a_limit_written_in_the_brief_restricts_the_run():
    sid, rid = await _session_with_run("roe-brief")
    async with session_scope() as s:
        ses = await sessions_repo.get(s, sid)
        ses.brief = "Quarterly review of the shop. Vulnerability scan only."
    r = LiveRunner(object(), rid)
    r.llm = object()
    r.backend = object()
    try:
        await r._load()
        assert r._engagement_mode == NO_EXPLOIT
        assert run_mode(rid) == NO_EXPLOIT
        assert "in the engagement brief" in r._engagement_constraints()
    finally:
        clear_run_mode(rid)


async def test_run_facts_reports_the_engine_record(monkeypatch):
    sid, rid = await _session_with_run("roe-facts")
    async with session_scope() as s:
        await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh 10.0.0.5:4001",
                                     "status": "running", "host": "10.0.0.5", "remote_addr": "10.0.0.5:4001",
                                     "pty": True})
        await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh :4444",
                                     "status": "running", "host": "203.0.113.9", "pty": True})
        await shells_repo.create(s, {"session_id": sid, "kind": "tool", "label": "web", "status": "idle",
                                     "pty": False})
        await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4444",
                                        "status": "listening", "sessions_count": 1})
        await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4445",
                                        "status": "closed", "sessions_count": 0})
        for sev in ("high", "high", "low"):
            await findings_repo.create(s, {"session_id": sid, "run_id": rid, "title": f"f {sev}",
                                           "severity": sev, "location": "https://t/x"})
        await findings_repo.create(s, {"session_id": sid, "run_id": "other-run", "title": "old",
                                       "severity": "critical", "location": "https://t/y"})

    r = LiveRunner(object(), rid)
    r.session_id = sid
    r._apply_engagement(EngagementMode(READ_ONLY, "Read-only", "run instruction"))
    r._blocked_actions = 2
    gate = asyncio.Event()
    task = asyncio.create_task(gate.wait(), name="executor:web")
    r._executor_tasks = {task}
    try:
        facts = await r._dispatch("run_facts", {})
    finally:
        gate.set()
        await task
        clear_run_mode(rid)
    assert facts["engagement_mode"] == READ_ONLY
    assert "Read-only" in facts["engagement_mode_reason"]
    assert facts["reverse_shells_caught"]["count"] == 1
    assert facts["reverse_shells_caught"]["shells"][0]["remote"] == "10.0.0.5:4001"
    assert [ls["bind"] for ls in facts["listeners_open"]] == ["0.0.0.0:4444"]
    assert facts["executors_running"] == {"count": 1, "names": ["web"]}
    assert facts["findings_this_run"]["total"] == 3
    assert facts["findings_this_run"]["by_severity"]["high"] == 2
    assert facts["findings_this_run"]["by_severity"]["critical"] == 0
    assert facts["findings_this_session"] == 4
    assert facts["blocked_actions"] == 2


class _Stream:
    def __init__(self, chunks):
        self._chunks = list(chunks)

    async def read(self, n):
        await asyncio.sleep(0)
        return self._chunks.pop(0) if self._chunks else b""


class _Proc:
    def __init__(self):
        self.stdout = _Stream([])
        self.stderr = _Stream([b"CONNECT 10.0.0.5:4001\n"])
        self.stdin = None
        self.closed = False

    async def wait(self):
        raise AssertionError("a refused shell was kept open")

    def close(self):
        self.closed = True


class _Backend:
    kind = "remote-docker"
    name = "redcell-exec-x"

    def __init__(self):
        self.proc = _Proc()

    async def connection(self):
        backend = self

        class _Conn:
            async def create_process(self, cmd, encoding=None):
                return backend.proc

        return _Conn()


class _Server:
    host = "203.0.113.9"


class _Bus:
    async def publish(self, channel, data):
        pass

    async def publish_json(self, channel, payload):
        pass

    async def subscribe(self, channel):
        if False:
            yield ""


async def test_remote_reverse_shell_is_closed_in_restricted_mode(monkeypatch):
    sid, rid = await _session_with_run("roe-remote")
    async with session_scope() as s:
        shell = await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh :4444",
                                             "status": "running", "host": "203.0.113.9", "pty": True})
        shell_id = shell.id
    r = LiveRunner(_Bus(), rid)
    r.session_id = sid
    r.backend = _Backend()
    r.server = _Server()
    r._apply_engagement(EngagementMode(NO_EXPLOIT, "do not exploit", "run instruction"))
    seen = _capture(monkeypatch, r)
    try:
        await r._remote_listener_bridge(4444, ids.new_id("lst"), shell_id)
        facts = await r._run_facts()
    finally:
        clear_run_mode(rid)
    assert r.backend.proc.closed
    assert any("closed a reverse shell from 10.0.0.5:4001" in text for _, _, text in seen)
    assert not any("caught reverse shell" in text for _, _, text in seen)
    async with session_scope() as s:
        row = await shells_repo.get(s, shell_id)
    assert row.status == "closed" and "engagement mode" in row.label
    assert facts["reverse_shells_closed_by_engagement_mode"] == 1
    assert r._blocked_actions == 1


class _Writer:
    def __init__(self):
        self.closed = False

    def get_extra_info(self, key):
        return ("10.0.0.7", 5555)

    def close(self):
        self.closed = True


async def test_local_listener_closes_shell_in_restricted_mode(monkeypatch):
    from redcell_core.engine import engagement

    sid, rid = await _session_with_run("roe-local")
    async with session_scope() as s:
        lst = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4444",
                                              "status": "listening", "sessions_count": 0})
        lid = lst.id
    emitted = []

    async def fake_emit(bus, run_id, source, typ, text):
        emitted.append((run_id, typ, text))
        return {}

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    engagement.set_run_mode(rid, READ_ONLY)
    writer = _Writer()
    try:
        await ListenerManager(_Bus())._on_connect(lid, sid, None, writer)
        refused = engagement.refused_shells(rid)
    finally:
        engagement.clear_run_mode(rid)
    assert writer.closed
    assert refused == 1
    assert emitted and "closed a reverse shell from 10.0.0.7:5555" in emitted[0][2]
    async with session_scope() as s:
        shells = await shells_repo.list_for_session(s, sid, kind="reverse")
        listener = await listeners_repo.get(s, lid)
    assert [sh.status for sh in shells] == ["closed"]
    assert listener.sessions_count == 1


async def test_restricted_delegate_context_does_not_push_credential_reuse(monkeypatch):
    sid, _ = await _session_with_run("roe-creds")
    from redcell_core.repositories import hosts as hosts_repo
    from redcell_core.repositories import loot as loot_repo

    async with session_scope() as s:
        await hosts_repo.create(s, {"session_id": sid, "host": "10.0.0.5"})
        await loot_repo.create(s, {"session_id": sid, "kind": "credential", "label": "admin",
                                   "value": "admin:Summer2024", "source": "sqli dump"})
    for mode, reuse in ((FULL, True), (READ_ONLY, False)):
        r = _runner(mode)
        r.session_id = sid
        ctx = await r._delegate_context()
        assert ("Summer2024" in ctx) is reuse
        assert ("Credential reuse" in ctx) is reuse
        assert ("does not allow using them" in ctx) is not reuse
        clear_run_mode(r.run_id)
