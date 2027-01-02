import asyncio
import contextlib
import json
from types import SimpleNamespace

import pytest
from redcell_core import steer
from redcell_core.bus import interception_channel
from redcell_core.engine.run import gating as gating_mod
from redcell_core.engine.run.gating import NON_ACTION_TOOLS, GatingMixin
from redcell_core.engine.tools import EXECUTOR_TOOLS, ORCHESTRATOR_TOOLS
from redcell_core.schemas import DecideInterceptionEventInput, OperatorWait
from redcell_core.signing import signed

EXPECTED_NON_ACTION_TOOLS = {
    "update_plan",
    "set_phase",
    "await_executors",
    "record_finding",
    "record_loot",
    "record_host",
    "record_entity",
    "list_skills",
    "list_shells",
    "message_operator",
    "ask_operator",
    "run_facts",
    "request_mode_change",
    "objective_met",
    "finish",
    "report",
    "read_playbook",
}
ACTION_TOOLS = sorted(
    {t["function"]["name"] for t in [*ORCHESTRATOR_TOOLS, *EXECUTOR_TOOLS]} - EXPECTED_NON_ACTION_TOOLS
)


class _FakeBus:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict]] = []
        self._queues: dict[str, asyncio.Queue[str]] = {}

    def _queue(self, channel: str) -> asyncio.Queue[str]:
        return self._queues.setdefault(channel, asyncio.Queue())

    async def publish_json(self, channel: str, payload: dict) -> None:
        self.published.append((channel, payload))
        await self._queue(channel).put(json.dumps(payload))

    async def subscribe(self, channel: str, ready: asyncio.Event | None = None):
        q = self._queue(channel)
        if ready is not None:
            ready.set()
        while True:
            yield await q.get()


class _FakeRunner(GatingMixin):
    def __init__(self, bus: _FakeBus, mode: str = "supervised", run_id: str = "run-1") -> None:
        self.bus = bus
        self.run_id = run_id
        self.session_id = "ses-1"
        self._interception_mode = mode
        self._interception_timeout = 5.0
        self._stop_requested = False
        self.events: list[tuple[str, str, str]] = []

    async def _event(self, source: str, typ: str, text: str) -> None:
        self.events.append((source, typ, text))


class _FakeSteer:
    def __init__(self) -> None:
        self.approved: dict[str, set[str]] = {}

    async def approve_tool_for_run(self, run_id: str, tool_name: str) -> None:
        self.approved.setdefault(run_id, set()).add(tool_name)

    async def is_tool_approved_for_run(self, run_id: str, tool_name: str) -> bool:
        return tool_name in self.approved.get(run_id, set())

    async def clear_approved_tools(self, run_id: str) -> None:
        self.approved.pop(run_id, None)


def _setup_fakes(monkeypatch, *, mode: str = "supervised", rules: list | None = None):
    state: dict = {
        "mode": mode,
        "rules": list(rules or []),
        "created": [],
        "decided": [],
        "emitted": [],
        "notified": [],
        "timer_events": [],
    }
    fake_steer = _FakeSteer()

    @contextlib.asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_get_session(_s, _sid):
        return SimpleNamespace(id="ses-1", name="Acme web", interception_mode=state["mode"])

    async def fake_list_rules(_s, _sid):
        return list(state["rules"])

    async def fake_create_event(_s, data):
        ev = SimpleNamespace(
            id=data.get("id") or f"ie-{len(state['created']) + 1}",
            created_at="2026-12-01T10:00:00Z",
            **{k: v for k, v in data.items() if k != "id"},
        )
        state["created"].append(ev)
        return ev

    async def fake_decide_event(_s, event_id, status, decided_by, *, only_pending=False):
        state["decided"].append((event_id, status, decided_by))
        return SimpleNamespace(id=event_id, status=status, decided_by=decided_by)

    async def fake_emit(_bus, run_id, source, typ, text, agent_id=None):
        state["emitted"].append((run_id, source, typ, text))

    async def fake_notify(_s, *, kind, title, body="", link=None):
        state["notified"].append({"kind": kind, "title": title, "body": body, "link": link})
        return SimpleNamespace(id="ntf-1")

    async def fake_pause_timer(_s, rid):
        state["timer_events"].append(("pause", rid))

    async def fake_resume_timer(_s, rid):
        state["timer_events"].append(("resume", rid))

    monkeypatch.setattr(gating_mod, "session_scope", fake_scope)
    monkeypatch.setattr(gating_mod.sessions_repo, "get", fake_get_session)
    monkeypatch.setattr(gating_mod.interceptions_repo, "list_rules", fake_list_rules)
    monkeypatch.setattr(gating_mod.interceptions_repo, "create_event", fake_create_event)
    monkeypatch.setattr(gating_mod.interceptions_repo, "decide_event", fake_decide_event)
    if hasattr(gating_mod, "runs_repo"):
        monkeypatch.setattr(gating_mod.runs_repo, "pause_timer", fake_pause_timer)
        monkeypatch.setattr(gating_mod.runs_repo, "resume_timer", fake_resume_timer)
    if hasattr(gating_mod, "notifications_repo"):
        monkeypatch.setattr(gating_mod.notifications_repo, "notify", fake_notify)
    from redcell_core import events as events_bus
    monkeypatch.setattr(events_bus, "emit", fake_emit)
    if hasattr(steer, "approve_tool_for_run"):
        monkeypatch.setattr(steer, "approve_tool_for_run", fake_steer.approve_tool_for_run)
        monkeypatch.setattr(steer, "is_tool_approved_for_run", fake_steer.is_tool_approved_for_run)
        monkeypatch.setattr(steer, "clear_approved_tools", fake_steer.clear_approved_tools)
    return state, fake_steer


async def test_supervised_skips_non_action_tools(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    runner = _FakeRunner(_FakeBus(), mode="supervised")
    for name in sorted(EXPECTED_NON_ACTION_TOOLS):
        assert await runner._intercept_tool(name, {"x": 1}) is None
    assert state["created"] == []
    assert state["notified"] == []
    assert state["timer_events"] == []


def test_only_reviewed_tools_skip_approval():
    assert NON_ACTION_TOOLS == EXPECTED_NON_ACTION_TOOLS
    assert {"delegate", "record_target_artifact", "save_file", "load_file", "show_to_operator"} <= set(ACTION_TOOLS)


@pytest.mark.parametrize("tool_name", [*ACTION_TOOLS, "a_tool_added_later"])
async def test_supervised_asks_before_every_other_tool(monkeypatch, tool_name):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="supervised")
    arguments = {"cleanup": "rm /var/www/x.php", "objective": "scan the host", "dest": "/root/.bashrc"}

    task = asyncio.create_task(runner._intercept_tool(tool_name, arguments))
    async with asyncio.timeout(2):
        while not state["created"]:
            await asyncio.sleep(0.01)
    event = state["created"][0]
    assert (event.tool_name, event.arguments) == (tool_name, arguments)
    channel = interception_channel(event.id)
    await bus.publish_json(channel, signed(channel, {"status": "denied"}))
    assert await asyncio.wait_for(task, 2) == {"error": f"tool call '{tool_name}' denied by operator"}


async def test_supervised_prompts_for_action_tools_pauses_timer_and_notifies(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="supervised")

    task = asyncio.create_task(runner._intercept_tool("shell_exec", {"shellId": "sh-1", "command": "id"}))
    while not state["notified"]:
        await asyncio.sleep(0.01)
    ev = state["created"][0]
    assert state["timer_events"] == [("pause", "run-1")]
    assert len(state["notified"]) == 1
    assert state["notified"][0]["kind"] == "operator_approval"
    assert state["notified"][0]["title"] == "A run is waiting for approval"
    assert f"approve={ev.id}" in state["notified"][0]["link"]
    assert "shell_exec" in state["notified"][0]["body"]

    channel = interception_channel(ev.id)
    await bus.publish_json(channel, signed(channel, {"status": "approved"}))
    assert await asyncio.wait_for(task, 2) is None
    assert state["timer_events"] == [("pause", "run-1"), ("resume", "run-1")]


async def test_switching_from_autonomous_to_supervised_takes_effect_immediately(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="autonomous")

    task = asyncio.create_task(runner._intercept_tool("start_listener", {"port": 4444}))
    while not state["created"]:
        await asyncio.sleep(0.01)
    ev = state["created"][0]
    channel = interception_channel(ev.id)
    await bus.publish_json(channel, signed(channel, {"status": "denied"}))
    res = await asyncio.wait_for(task, 2)
    assert res == {"error": "tool call 'start_listener' denied by operator"}


async def test_approve_all_of_this_kind_for_this_run_skips_later_calls_same_run_only(monkeypatch):
    state, fake_steer = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="supervised", run_id="run-1")

    task = asyncio.create_task(runner._intercept_tool("shell_exec", {"shellId": "sh-1", "command": "id"}))
    while not state["created"]:
        await asyncio.sleep(0.01)
    ev1 = state["created"][0]
    ch1 = interception_channel(ev1.id)
    await bus.publish_json(ch1, signed(ch1, {"status": "approved", "approveToolForRun": True}))
    assert await asyncio.wait_for(task, 2) is None

    assert await runner._intercept_tool("shell_exec", {"shellId": "sh-1", "command": "whoami"}) is None
    assert len(state["created"]) == 1
    assert fake_steer.approved == {}

    other_tool = asyncio.create_task(runner._intercept_tool("start_listener", {"port": 4444}))
    while len(state["created"]) < 2:
        await asyncio.sleep(0.01)
    ev2 = state["created"][1]
    ch2 = interception_channel(ev2.id)
    await bus.publish_json(ch2, signed(ch2, {"status": "approved"}))
    assert await asyncio.wait_for(other_tool, 2) is None

    other_run = _FakeRunner(bus, mode="supervised", run_id="run-2")
    next_run_call = asyncio.create_task(other_run._intercept_tool("shell_exec", {"shellId": "sh-1", "command": "id"}))
    while len(state["created"]) < 3:
        await asyncio.sleep(0.01)
    ev3 = state["created"][2]
    ch3 = interception_channel(ev3.id)
    await bus.publish_json(ch3, signed(ch3, {"status": "approved"}))
    assert await asyncio.wait_for(next_run_call, 2) is None


@pytest.mark.parametrize(("saved", "expected"), [
    ("approved", None),
    ("denied", {"error": "tool call 'shell_exec' denied by operator"}),
])
async def test_grant_stored_while_the_call_is_being_created_is_used(monkeypatch, saved, expected):
    state, fake_steer = _setup_fakes(monkeypatch, mode="supervised")
    create = gating_mod.interceptions_repo.create_event

    async def create_then_grant(s, data):
        event = await create(s, data)
        await fake_steer.approve_tool_for_run("run-1", "shell_exec")
        return event

    async def decide(_s, event_id, status, decided_by, *, only_pending=False):
        assert only_pending
        state["decided"].append((event_id, status, decided_by))
        return SimpleNamespace(id=event_id, status=saved)

    monkeypatch.setattr(gating_mod.interceptions_repo, "create_event", create_then_grant)
    monkeypatch.setattr(gating_mod.interceptions_repo, "decide_event", decide)
    runner = _FakeRunner(_FakeBus(), mode="supervised")
    assert await asyncio.wait_for(runner._intercept_tool("shell_exec", {"command": "id"}), 2) == expected
    assert state["decided"] == [(state["created"][0].id, "approved", "human")]
    assert state["notified"] == []
    assert state["timer_events"] == [("pause", "run-1"), ("resume", "run-1")]


async def test_rules_mode_deny_still_blocks_even_if_tool_approved_for_run(monkeypatch):
    deny_rule = SimpleNamespace(
        id="ir-1",
        tool_filter="shell_exec",
        pattern_type="literal",
        pattern="rm -rf",
        action="deny",
    )
    state, fake_steer = _setup_fakes(monkeypatch, mode="rules", rules=[deny_rule])
    await fake_steer.approve_tool_for_run("run-1", "shell_exec")
    runner = _FakeRunner(_FakeBus(), mode="rules", run_id="run-1")
    runner._approved_tools_for_run = {"shell_exec"}
    res = await runner._intercept_tool("shell_exec", {"command": "rm -rf /tmp/x"})
    assert res == {"error": "tool call 'shell_exec' denied by interception rule"}
    assert state["created"] == []


def _rule(action: str, tool: str, pattern: str = "") -> SimpleNamespace:
    return SimpleNamespace(id=f"ir-{action}", tool_filter=tool, pattern_type="literal", pattern=pattern, action=action)


async def test_supervised_deny_rule_blocks_a_tool_that_skips_approval(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, rules=[_rule("deny", "record_loot", "password")])
    runner = _FakeRunner(_FakeBus())
    res = await runner._intercept_tool("record_loot", {"label": "password"})
    assert res == {"error": "tool call 'record_loot' denied by interception rule"}
    assert await runner._intercept_tool("record_loot", {"label": "flag"}) is None
    assert state["created"] == []


async def test_supervised_deny_rule_blocks_a_tool_approved_for_the_run(monkeypatch):
    state, fake_steer = _setup_fakes(monkeypatch, rules=[_rule("deny", "shell_exec", "rm -rf")])
    await fake_steer.approve_tool_for_run("run-1", "shell_exec")
    runner = _FakeRunner(_FakeBus())
    res = await runner._intercept_tool("shell_exec", {"command": "rm -rf /tmp/x"})
    assert res == {"error": "tool call 'shell_exec' denied by interception rule"}
    assert await runner._intercept_tool("shell_exec", {"command": "id"}) is None
    assert state["created"] == []


@pytest.mark.parametrize(("action", "tool_name", "rule_id"), [
    ("pause", "record_loot", "ir-pause"),
    ("allow", "shell_exec", None),
])
async def test_supervised_still_asks_with_a_pause_or_allow_rule(monkeypatch, action, tool_name, rule_id):
    state, _ = _setup_fakes(monkeypatch, rules=[_rule(action, tool_name)])
    bus = _FakeBus()
    task = asyncio.create_task(_FakeRunner(bus)._intercept_tool(tool_name, {"x": 1}))
    async with asyncio.timeout(2):
        while not state["created"]:
            await asyncio.sleep(0.01)
    event = state["created"][0]
    assert event.rule_id == rule_id
    channel = interception_channel(event.id)
    await bus.publish_json(channel, signed(channel, {"status": "denied"}))
    assert await asyncio.wait_for(task, 2) == {"error": f"tool call '{tool_name}' denied by operator"}


async def test_stop_requested_unblocks_pending_approval_and_resolves_event(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="supervised")

    task = asyncio.create_task(runner._intercept_tool("shell_exec", {"command": "id"}))
    while not state["notified"]:
        await asyncio.sleep(0.01)
    ev = state["created"][0]
    runner._stop_requested = True
    res = await asyncio.wait_for(task, 2)
    assert res is not None and "error" in res
    assert (ev.id, "denied", "system") in state["decided"]
    assert state["timer_events"] == [("pause", "run-1"), ("resume", "run-1")]


async def test_concurrent_approvals_pause_once_and_resume_when_last_finishes(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="supervised")

    t1 = asyncio.create_task(runner._intercept_tool("shell_exec", {"command": "id"}))
    t2 = asyncio.create_task(runner._intercept_tool("start_listener", {"port": 4444}))
    while len(state["notified"]) < 2:
        await asyncio.sleep(0.01)
    assert state["timer_events"] == [("pause", "run-1")]

    ev1, ev2 = state["created"][0], state["created"][1]
    await bus.publish_json(interception_channel(ev1.id), signed(interception_channel(ev1.id), {"status": "approved"}))
    assert await asyncio.wait_for(t1, 2) is None
    assert state["timer_events"] == [("pause", "run-1")]

    await bus.publish_json(interception_channel(ev2.id), signed(interception_channel(ev2.id), {"status": "approved"}))
    assert await asyncio.wait_for(t2, 2) is None
    assert state["timer_events"] == [("pause", "run-1"), ("resume", "run-1")]


async def test_cancel_while_the_timer_pauses_releases_the_wait(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    runner = _FakeRunner(_FakeBus(), mode="supervised")
    pausing = asyncio.Event()

    async def stuck_pause(_s, _rid):
        pausing.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(gating_mod.runs_repo, "pause_timer", stuck_pause)
    before = asyncio.all_tasks()
    task = asyncio.create_task(runner._intercept_tool("shell_exec", {"command": "id"}))
    await asyncio.wait_for(pausing.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runner._approval_wait_count == 0
    assert asyncio.all_tasks() == before
    assert state["timer_events"] == [("resume", "run-1")]


async def test_a_wait_that_starts_during_a_resume_leaves_the_timer_paused(monkeypatch):
    _setup_fakes(monkeypatch, mode="supervised")
    runner = _FakeRunner(_FakeBus(), mode="supervised")
    resuming, release = asyncio.Event(), asyncio.Event()
    saved = []

    async def pause(_s, _rid):
        saved.append("paused")

    async def slow_resume(_s, _rid):
        resuming.set()
        await release.wait()
        saved.append("running")

    monkeypatch.setattr(gating_mod.runs_repo, "pause_timer", pause)
    monkeypatch.setattr(gating_mod.runs_repo, "resume_timer", slow_resume)
    await runner._begin_approval_wait()
    ending = asyncio.create_task(runner._end_approval_wait())
    await asyncio.wait_for(resuming.wait(), 2)
    starting = asyncio.create_task(runner._begin_approval_wait())
    await asyncio.sleep(0.01)
    release.set()
    await asyncio.wait_for(asyncio.gather(ending, starting), 2)
    assert saved == ["paused", "running", "paused"]


async def test_fast_decision_published_during_notify_is_not_missed(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    bus = _FakeBus()
    runner = _FakeRunner(bus, mode="supervised")

    async def decide_during_notify(tool_name, arguments, event_id):
        channel = interception_channel(event_id)
        await bus.publish_json(channel, signed(channel, {"status": "denied"}))

    runner._notify_approval = decide_during_notify
    res = await asyncio.wait_for(runner._intercept_tool("shell_exec", {"command": "id"}), 2)
    assert res == {"error": "tool call 'shell_exec' denied by operator"}
    assert state["timer_events"] == [("pause", "run-1"), ("resume", "run-1")]


@pytest.mark.parametrize(("saved", "expected"), [
    ("denied", {"error": "tool call 'shell_exec' denied by operator"}),
    ("approved", None),
])
async def test_an_answer_saved_as_the_wait_times_out_is_kept(monkeypatch, saved, expected):
    _setup_fakes(monkeypatch, mode="supervised")
    runner = _FakeRunner(_FakeBus(), mode="supervised")
    runner._interception_timeout = 0.01

    async def already_decided(_s, event_id, status, decided_by, *, only_pending=False):
        assert only_pending
        return SimpleNamespace(id=event_id, status=saved, decided_by="human")

    monkeypatch.setattr(gating_mod.interceptions_repo, "decide_event", already_decided)
    assert await asyncio.wait_for(runner._intercept_tool("shell_exec", {"command": "id"}), 2) == expected


async def test_a_failure_while_asking_does_not_leave_the_call_pending(monkeypatch):
    state, _ = _setup_fakes(monkeypatch, mode="supervised")
    runner = _FakeRunner(_FakeBus())

    async def broken(*_a):
        raise RuntimeError("no database")

    runner._event = broken
    with pytest.raises(RuntimeError):
        await runner._intercept_tool("shell_exec", {"command": "id"})
    assert state["decided"] == [(state["created"][0].id, "denied", "system")]
    assert runner._approval_wait_count == 0


def test_operator_wait_and_decide_schemas_support_approvals():
    question = OperatorWait(message_id="msg-1", asked_at="2026-12-01T10:00:00Z", question="Continue?")
    assert question.kind == "question"
    assert question.pending_count == 0

    approval = OperatorWait(
        kind="approval",
        asked_at="2026-12-01T10:00:00Z",
        event_id="ie-1",
        tool_name="shell_exec",
        pending_count=2,
    )
    dumped = approval.model_dump(by_alias=True)
    assert dumped["kind"] == "approval"
    assert dumped["eventId"] == "ie-1"
    assert dumped["toolName"] == "shell_exec"
    assert dumped["pendingCount"] == 2

    decide = DecideInterceptionEventInput.model_validate({"status": "approved", "approveToolForRun": True})
    assert decide.approve_tool_for_run is True
