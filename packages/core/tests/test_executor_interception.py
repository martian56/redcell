"""Interception modes and rules apply to the tool calls executors make."""

import asyncio
import contextlib
import json
from types import SimpleNamespace

import pytest
from redcell_core.bus import interception_channel
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.run import executor as executor_mod
from redcell_core.engine.run.decisions import _decision_outcome
from redcell_core.engine.runner import LiveRunner
from redcell_core.signing import signed
from test_supervised_approval import _FakeBus, _rule, _setup_fakes


@contextlib.asynccontextmanager
async def _no_db():
    yield None


async def _nothing(*_a, **_k):
    return None


def _call(name, cid="c1", **args):
    return {"id": cid, "name": name, "arguments": json.dumps(args)}


class _Executors:
    """A live runner without a database, whose executors follow a script of tool calls."""

    def __init__(self, monkeypatch, scripts):
        self.runner = r = LiveRunner(_FakeBus(), "run-1")
        r.session_id = "ses-1"
        r._interception_timeout = 5.0
        self.ran: list[str] = []
        self.events: list[tuple[str, str, str]] = []
        self.closed: list[tuple[str, str]] = []
        self.answers: dict[str, list[str]] = {name: [] for name in scripts}
        replies = {name: [[call] for call in calls] for name, calls in scripts.items()}

        async def complete(messages, tools, source):
            self.answers[source] = [m["content"] for m in messages if m.get("role") == "tool"]
            calls = replies[source].pop(0) if replies[source] else [_call("report", "end", summary="done")]
            return {"content": "", "tool_calls": calls}, messages

        async def preamble(*_a, **_k):
            return []

        async def event(source, kind, text):
            self.events.append((source, kind, text))

        async def opened(_agent, tool, _args, **_k):
            return f"dec-{tool}"

        async def closed(decision_id, result, *, outcome=None):
            self.closed.append((decision_id, outcome or _decision_outcome(result)))

        async def run(command, on_output=None):
            self.ran.append(command)
            return ExecResult(exit_code=0, output="ok")

        async def toolset(name, _args):
            self.ran.append(name)
            return {"ok": True}

        async def not_stopped():
            return False

        async def no_exclusions():
            return []

        monkeypatch.setattr(executor_mod, "session_scope", _no_db)
        monkeypatch.setattr(executor_mod.agents_repo, "update", _nothing)
        for name in ("_gate", "_command_scope_block", "_scope_block", "_exclusion_block", "_governor_acquire",
                     "_record_coverage_for_command", "_record_coverage_for_url", "_track_uploads",
                     "_capture_traffic"):
            monkeypatch.setattr(r, name, _nothing)
        for name, fake in {"_complete_in_context": complete, "_executor_preamble": preamble, "_event": event,
                           "_decision_open": opened, "_decision_close": closed, "_exec": run,
                           "_dispatch_toolset": toolset, "_stopped": not_stopped,
                           "_current_exclusions": no_exclusions}.items():
            monkeypatch.setattr(r, name, fake)

    def start(self, name="recon"):
        return asyncio.create_task(
            self.runner._delegate_steps(name, "scan", 6, None, f"ag-{name}", f"sh-{name}", None))

    async def finish(self, name="recon"):
        return await asyncio.wait_for(self.start(name), 5)

    async def decide(self, event, **payload):
        channel = interception_channel(event.id)
        await self.runner.bus.publish_json(channel, signed(channel, payload))


async def _until(ready):
    async with asyncio.timeout(3):
        while not ready():
            await asyncio.sleep(0.01)


async def test_a_command_waits_for_approval_and_then_runs(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    task = x.start()
    await _until(lambda: state["notified"])
    [event] = state["created"]
    assert (event.tool_name, event.agent_id, event.status) == ("run_command", "ag-recon", "pending")
    assert x.events[-1] == ("recon", "steer", "awaiting operator approval for run_command")
    assert x.ran == [] and not any(text.startswith("$ ") for _, _, text in x.events)

    await x.decide(event, status="approved")
    out = await asyncio.wait_for(task, 5)
    assert x.ran == ["id"] and out["commands_run"] == 1
    assert "[exit 0] id" in out["commands_record"]


async def test_a_denied_command_does_not_run_and_the_executor_goes_on(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    task = x.start()
    await _until(lambda: state["notified"])
    await x.decide(state["created"][0], status="denied")
    out = await asyncio.wait_for(task, 5)
    assert x.ran == [] and out["commands_run"] == 0 and out["summary"] == "done"
    assert x.answers["recon"] == ["tool call 'run_command' denied by operator"]
    assert "[blocked] id" in out["commands_record"]
    assert x.closed == [("dec-run_command", "blocked"), ("dec-report", "ok")]


async def test_no_answer_in_time_denies_the_command(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    x.runner._interception_timeout = 0.05
    await x.finish()
    assert x.ran == []
    assert x.answers["recon"] == ["tool call 'run_command' was not approved in time and did not run"]
    assert state["decided"] == [(state["created"][0].id, "denied", "timeout")]
    assert x.runner._approval_wait_count == 0


@pytest.mark.parametrize("mode", ["rules", "supervised"])
async def test_a_deny_rule_blocks_an_executor_command(monkeypatch, mode):
    state, _ = _setup_fakes(monkeypatch, mode=mode, rules=[_rule("deny", "run_command", "sqlmap")])
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="sqlmap -u http://t")]})
    await x.finish()
    assert x.ran == [] and state["created"] == []
    assert x.answers["recon"] == ["tool call 'run_command' denied by interception rule"]


@pytest.mark.parametrize("rules", [[], [_rule("allow", "run_command", "id")]])
async def test_rules_mode_runs_a_command_that_no_rule_stops(monkeypatch, rules):
    state, _ = _setup_fakes(monkeypatch, mode="rules", rules=rules)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    await x.finish()
    assert x.ran == ["id"] and state["created"] == []


@pytest.mark.parametrize("call", [
    _call("nmap_scan", target="10.0.0.5"), _call("browser_open", url="http://t"), _call("mobile", action="packages"),
    _call("shell_exec", shellId="sh-1", command="id"), _call("save_file", path="/tmp/x"),
    _call("a_tool_added_later"),
])
async def test_every_acting_tool_asks_once(monkeypatch, call):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [call]})
    monkeypatch.setattr(x.runner, "_shell_exec_block", _nothing)
    for name in ("_dispatch_browser", "_mobile", "_shell_exec", "_save_file"):
        async def ran(*_a, name=name, **_k):
            x.ran.append(name)
            return {"ok": True}
        monkeypatch.setattr(x.runner, name, ran)
    task = x.start()
    await _until(lambda: state["notified"])
    assert x.ran == []
    await x.decide(state["created"][0], status="approved")
    await asyncio.wait_for(task, 5)
    assert [e.tool_name for e in state["created"]] == [call["name"]]
    assert len(x.ran) == (0 if call["name"] == "a_tool_added_later" else 1)


async def test_recording_and_reporting_do_not_ask(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("record_host", host="t"), _call("read_playbook", playbook="x")]})

    async def record(_args):
        return {"recorded": True}

    monkeypatch.setattr(x.runner, "_record_host", record)
    out = await x.finish()
    assert out["summary"] == "done" and state["created"] == []
    assert json.loads(x.answers["recon"][0]) == {"recorded": True}


async def test_a_refused_command_or_target_is_never_put_to_the_operator(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [
        _call("run_command", command="rm -rf /"), _call("nmap_scan", target="evil.com")]})

    async def out_of_scope(target):
        return {"error": f"target {target!r} is out of scope (t)"}

    monkeypatch.setattr(x.runner, "_scope_block", out_of_scope)
    await x.finish()
    assert x.ran == [] and state["created"] == []
    assert "destructive" in x.answers["recon"][0] and "out of scope" in x.answers["recon"][1]
    assert [outcome for _, outcome in x.closed] == ["blocked", "blocked", "ok"]


async def test_a_host_excluded_during_the_wait_is_not_touched(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="curl http://t")]})
    task = x.start()
    await _until(lambda: state["notified"])

    async def excluded(_text):
        return {"error": "blocked: this targets excluded host(s) t"}

    monkeypatch.setattr(x.runner, "_exclusion_block", excluded)
    await x.decide(state["created"][0], status="approved")
    await asyncio.wait_for(task, 5)
    assert x.ran == [] and "excluded host" in x.answers["recon"][0]


async def test_a_script_for_a_page_outside_the_scope_is_never_put_to_the_operator(monkeypatch):
    from redcell_core.engine.run import browser_mobile as browser_mod

    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("browser_eval", expression="document.title")]})
    owners = []

    async def location():
        return {"ok": True, "url": "https://elsewhere.test/"}

    async def owner(_sid):
        return "agent"

    monkeypatch.setattr(browser_mod.steer, "get_browser_owner", owner)
    x.runner.scope = "t"
    x.runner._browser = SimpleNamespace(set_owner=owners.append, location=location)
    await x.finish()
    assert x.ran == [] and state["created"] == []
    assert owners == ["agent"] and "outside the session scope" in x.answers["recon"][0]


async def test_a_tool_approved_for_the_run_does_not_start_once_the_objective_is_met(monkeypatch):
    _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})

    async def approved_while_the_run_ends(*_a, **_k):
        x.runner._objective_met = True
        return None

    monkeypatch.setattr(x.runner, "_intercept_tool", approved_while_the_run_ends)
    await x.finish()
    assert x.ran == [] and x.answers["recon"][0] == executor_mod._OBJECTIVE_MET_NOTE


def _two(monkeypatch):
    return _Executors(monkeypatch, {"recon": [_call("run_command", command="id")],
                                    "web": [_call("run_command", command="whoami"),
                                            _call("run_command", command="uname")]})


async def test_two_executors_can_wait_at_once(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _two(monkeypatch)
    tasks = [x.start("recon"), x.start("web")]
    await _until(lambda: len(state["notified"]) == 2)
    assert x.runner._approval_wait_count == 2
    by_agent = {e.agent_id: e for e in state["created"]}
    assert {s for s, _, text in x.events if text.startswith("awaiting")} == {"recon", "web"}
    await x.decide(by_agent["ag-recon"], status="denied")
    await asyncio.wait_for(tasks[0], 5)
    assert x.ran == [] and state["timer_events"] == [("pause", "run-1")]

    await x.decide(by_agent["ag-web"], status="approved", approveToolForRun=True)
    await asyncio.wait_for(tasks[1], 5)
    assert x.ran == ["whoami", "uname"] and len(state["created"]) == 2
    assert x.runner._approval_wait_count == 0
    assert state["timer_events"] == [("pause", "run-1"), ("resume", "run-1")]


async def test_stop_denies_every_waiting_call(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _two(monkeypatch)
    tasks = [x.start("recon"), x.start("web")]
    await _until(lambda: len(state["notified"]) == 2)
    x.runner._approved_tools_for_run = {"run_command"}
    x.runner._stop_requested = True
    await asyncio.wait_for(asyncio.gather(*tasks), 5)
    assert x.ran == [] and len(state["created"]) == 2
    assert sorted(state["decided"]) == sorted((e.id, "denied", "system") for e in state["created"])
    assert x.runner._approval_wait_count == 0


async def test_stop_while_an_approval_is_being_cleared_keeps_the_call_from_running(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    end_wait = x.runner._end_approval_wait

    async def end_wait_then_stop():
        await end_wait()
        x.runner._stop_requested = True

    x.runner._end_approval_wait = end_wait_then_stop
    task = x.start()
    await _until(lambda: state["notified"])
    await x.decide(state["created"][0], status="approved")
    await asyncio.wait_for(task, 5)
    assert x.ran == []


async def test_stop_while_the_target_is_being_checked_asks_nothing(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("nmap_scan", target="t")]})

    async def stopped_meanwhile(_target):
        x.runner._stop_requested = True
        return None

    monkeypatch.setattr(x.runner, "_scope_block", stopped_meanwhile)
    await x.finish()
    assert x.ran == [] and state["created"] == [] and state["notified"] == []
    assert "cancelled because the run stopped" in x.answers["recon"][0]


async def test_stop_keeps_a_call_from_running_on_a_grant_made_while_it_was_being_put(monkeypatch):
    from redcell_core import steer as steer_mod

    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    asked = []

    async def granted_after_the_first_look(run_id, tool):
        asked.append(tool)
        if len(asked) < 2:
            return False
        x.runner._stop_requested = True
        return True

    monkeypatch.setattr(steer_mod, "is_tool_approved_for_run", granted_after_the_first_look)
    await x.finish()
    assert x.ran == [] and len(state["created"]) == 1 and state["notified"] == []
    assert "cancelled because the run stopped" in x.answers["recon"][0]
    assert x.runner._approval_wait_count == 0


async def test_cancelling_an_executor_denies_its_waiting_call(monkeypatch):
    state, _ = _setup_fakes(monkeypatch)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id")]})
    task = x.start()
    await _until(lambda: state["notified"])
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert x.ran == [] and state["decided"] == [(state["created"][0].id, "denied", "system")]
    assert x.closed == [("dec-run_command", "interrupted")]
    assert x.runner._approval_wait_count == 0


async def test_autonomous_mode_asks_nothing_and_reads_the_session_once_per_call(monkeypatch):
    from redcell_core.engine.run import gating as gating_mod

    state, _ = _setup_fakes(monkeypatch, mode="autonomous", rules=[_rule("deny", "run_command", "id")])
    reads = []

    async def get(_s, sid):
        reads.append(sid)
        return SimpleNamespace(interception_mode="autonomous")

    monkeypatch.setattr(gating_mod.sessions_repo, "get", get)
    x = _Executors(monkeypatch, {"recon": [_call("run_command", command="id"), _call("nmap_scan", target="t")]})
    await x.finish()
    assert x.ran == ["id", "nmap_scan"]
    assert len(reads) == 3
    assert state["created"] == [] and state["timer_events"] == []
    assert not any("approval" in text for _, _, text in x.events)
