"""Panel hints: the runner tells the console once per run which panel became worth
showing, for the browser, a caught reverse shell, the device, findings and the plan,
and a hint that fails to emit never breaks the tool call behind it."""

import asyncio
import json

from redcell_core import events as events_mod
from redcell_core.db import session_scope
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.listeners import ListenerManager
from redcell_core.engine.run.panels import PANEL_HINT, panel_hint_text
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import ids
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


class _FakeBus:
    def __init__(self):
        self.published = []

    async def publish_json(self, channel, payload):
        self.published.append((channel, payload))

    async def publish(self, channel, data):
        self.published.append((channel, data))

    async def subscribe(self, channel):
        if False:
            yield ""


class _FakeBrowser:
    def set_owner(self, owner):
        pass

    async def open(self, url):
        return {"ok": True, "url": url}

    async def read(self):
        return {"ok": True, "text": "hi"}


def _capture(r: LiveRunner) -> list[tuple[str, str, str]]:
    seen: list[tuple[str, str, str]] = []

    async def fake_event(source, typ, text):
        seen.append((source, typ, text))

    r._event = fake_event
    return seen


def _hints(seen) -> list[dict]:
    return [json.loads(text) for _, typ, text in seen if typ == PANEL_HINT]


async def _session_with_run(name: str):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
        ses.active_run_id = run.id
        return ses.id, run.id


def test_panel_hint_text_is_stable_json():
    assert json.loads(panel_hint_text("browser", "why")) == {"panel": "browser", "reason": "why"}


async def test_hint_is_persisted_and_published_once_per_panel():
    bus = _FakeBus()
    r = LiveRunner(bus, ids.new_id("run-hint"))
    await r._hint_panel("browser", "the agent opened the browser")
    await r._hint_panel("browser", "again")
    await r._hint_panel("plan", "the agent wrote a task plan")
    payloads = [p for _, p in bus.published]
    assert [p["type"] for p in payloads] == [PANEL_HINT, PANEL_HINT]
    assert [json.loads(p["text"]) for p in payloads] == [
        {"panel": "browser", "reason": "the agent opened the browser"},
        {"panel": "plan", "reason": "the agent wrote a task plan"},
    ]
    async with session_scope() as s:
        rows = await events_repo.list_for_run(s, r.run_id, type=PANEL_HINT)
    assert sorted(json.loads(row.text)["panel"] for row in rows) == ["browser", "plan"]


async def test_hint_emit_failure_is_swallowed_and_retried_later():
    r = LiveRunner(_FakeBus(), ids.new_id("run-hint"))
    calls = []

    async def failing(source, typ, text):
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("bus down")

    r._event = failing
    await r._hint_panel("findings", "x")
    await r._hint_panel("findings", "x")
    await r._hint_panel("findings", "x")
    assert len(calls) == 2


async def test_first_browser_use_hints_browser_once():
    r = LiveRunner(_FakeBus(), ids.new_id("run-hint"))
    r._browser = _FakeBrowser()
    seen = _capture(r)
    await r._dispatch_browser("browser_open", {"url": "https://x"})
    await r._dispatch_browser("browser_read", {})
    assert _hints(seen) == [{"panel": "browser", "reason": "the agent opened the browser"}]


async def test_browser_tool_survives_a_failing_hint():
    r = LiveRunner(None, ids.new_id("run-hint"))
    r._browser = _FakeBrowser()
    out = await r._dispatch_browser("browser_open", {"url": "https://x"})
    assert out == {"ok": True, "url": "https://x"}


class _DeviceBackend:
    kind = "device-host"

    async def run(self, cmd, on_output=None):
        return ExecResult(exit_code=0, output="package:com.x")


async def test_first_device_action_hints_device_once():
    r = LiveRunner(_FakeBus(), ids.new_id("run-hint"))
    r.backend = _DeviceBackend()
    seen = _capture(r)
    assert (await r._mobile({"action": "packages"}))["ok"]
    assert (await r._mobile({"action": "packages"}))["ok"]
    assert [h["panel"] for h in _hints(seen)] == ["device"]


async def test_no_device_hint_without_a_device():
    class _Plain:
        kind = "docker"

    r = LiveRunner(_FakeBus(), ids.new_id("run-hint"))
    r.backend = _Plain()
    seen = _capture(r)
    assert not (await r._mobile({"action": "packages"}))["ok"]
    assert _hints(seen) == []


async def test_first_finding_hints_findings_once():
    sid, rid = await _session_with_run("hint-findings")
    r = LiveRunner(_FakeBus(), rid)
    r.session_id = sid
    seen = _capture(r)
    await r._record_finding({"title": "xss a", "location": "https://t/a", "severity": "info"})
    await r._record_finding({"title": "xss b", "location": "https://t/b", "severity": "info"})
    await r._record_finding({"title": "xss a", "location": "https://t/a", "severity": "info"})
    assert _hints(seen) == [{"panel": "findings", "reason": "the agent recorded a finding"}]


async def test_finding_survives_a_failing_hint():
    sid, rid = await _session_with_run("hint-findings-fail")
    r = LiveRunner(_FakeBus(), rid)
    r.session_id = sid

    async def flaky(source, typ, text):
        if typ == PANEL_HINT:
            raise RuntimeError("bus down")

    r._event = flaky
    out = await r._record_finding({"title": "sqli", "location": "https://t/q", "severity": "info"})
    assert out["recorded"] is True


async def test_first_plan_hints_plan_once_and_not_on_rejected_plan():
    _, rid = await _session_with_run("hint-plan")
    r = LiveRunner(_FakeBus(), rid)
    seen = _capture(r)
    assert "error" in await r._update_plan({"tasks": "nope"})
    assert _hints(seen) == []
    assert (await r._update_plan({"tasks": [{"title": "map"}]}))["ok"]
    assert (await r._update_plan({"tasks": [{"title": "map", "status": "done"}]}))["ok"]
    assert _hints(seen) == [{"panel": "plan", "reason": "the agent wrote a task plan"}]


async def test_plan_update_survives_a_failing_hint():
    _, rid = await _session_with_run("hint-plan-fail")
    r = LiveRunner(_FakeBus(), rid)

    async def flaky(source, typ, text):
        if typ == PANEL_HINT:
            raise RuntimeError("bus down")

    r._event = flaky
    assert (await r._update_plan({"tasks": [{"title": "map"}]}))["ok"]


class _Stream:
    def __init__(self, chunks):
        self._chunks = list(chunks)

    async def read(self, n):
        await asyncio.sleep(0)
        return self._chunks.pop(0) if self._chunks else b""


class _Proc:
    def __init__(self):
        self.stdout = _Stream([])
        self.stderr = _Stream([b"CONNECT 10.0.0.5:4001\n", b"CONNECT 10.0.0.6:4002\n"])
        self.stdin = None

    async def wait(self):
        return 0


class _Conn:
    async def create_process(self, cmd, encoding=None):
        return _Proc()


class _RemoteBackend:
    kind = "remote-docker"
    name = "redcell-exec-x"

    async def connection(self):
        return _Conn()


class _Server:
    host = "203.0.113.9"


async def test_remote_reverse_shell_hints_terminals_once():
    r = LiveRunner(_FakeBus(), ids.new_id("run-hint"))
    r.backend = _RemoteBackend()
    r.server = _Server()
    seen = _capture(r)

    async def no_phase(phase):
        return phase

    r._advance_phase = no_phase
    await r._remote_listener_bridge(4444, ids.new_id("lst"), ids.new_id("sh"))
    assert sum(1 for _, typ, _ in seen if typ == "net") == 2
    assert _hints(seen) == [{"panel": "terminals", "reason": "the agent caught a reverse shell"}]


async def test_local_listener_hints_terminals_once_per_run(monkeypatch):
    sid, rid = await _session_with_run("hint-listener")
    emitted = []

    async def fake_emit(bus, run_id, source, typ, text):
        emitted.append((run_id, typ, text))
        return {}

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    mgr = ListenerManager(_FakeBus())
    await mgr._announce(sid, "caught reverse shell from 1.2.3.4:5")
    await mgr._announce(sid, "caught reverse shell from 1.2.3.4:6")
    hints = [json.loads(t) for run_id, typ, t in emitted if typ == PANEL_HINT and run_id == rid]
    assert hints == [{"panel": "terminals", "reason": "the agent caught a reverse shell"}]
    assert sum(1 for _, typ, _ in emitted if typ == "net") == 2


async def test_local_listener_survives_a_failing_hint(monkeypatch):
    sid, _ = await _session_with_run("hint-listener-fail")

    async def flaky_emit(bus, run_id, source, typ, text):
        if typ == PANEL_HINT:
            raise RuntimeError("bus down")
        return {}

    monkeypatch.setattr(events_mod, "emit", flaky_emit)
    mgr = ListenerManager(_FakeBus())
    await mgr._announce(sid, "caught reverse shell from 1.2.3.4:5")
