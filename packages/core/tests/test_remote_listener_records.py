"""A remote listener is reported with the machine it runs on, and is closed when the run stops while it starts."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core.engine.reporting import narrative as narrative_mod
from redcell_core.engine.reporting.footholds import listener_row, open_footholds
from redcell_core.engine.run import reverse_shell as reverse_shell_mod
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import shells as shells_repo
from redcell_core.schemas import LlmSettings


class Records:
    def __init__(self):
        self.shells, self.listeners = {}, {}

    def add_listener(self, lid, bind="0.0.0.0:4444"):
        self.listeners[lid] = SimpleNamespace(id=lid, bind=bind, status="listening", created_at="t")

    async def create_shell(self, s, data):
        row = SimpleNamespace(**{"id": "sh-other", "remote_addr": None, "created_at": "t", **data})
        self.shells[row.id] = row
        return row

    async def set_shell(self, s, shell_id, status):
        self.shells[shell_id].status = status

    async def set_listener(self, s, lid, status):
        self.listeners[lid].status = status

    async def list_shells(self, s, sid, *, kind, status):
        return [r for r in self.shells.values() if r.kind == kind and r.status == status]

    async def list_listeners(self, s, sid, *, status):
        return [r for r in self.listeners.values() if r.status == status]


@pytest.fixture
def records(monkeypatch):
    rec = Records()

    @asynccontextmanager
    async def scope():
        yield None

    monkeypatch.setattr(reverse_shell_mod, "session_scope", scope)
    monkeypatch.setattr(shells_repo, "create", rec.create_shell)
    monkeypatch.setattr(shells_repo, "set_status", rec.set_shell)
    monkeypatch.setattr(shells_repo, "list_for_session", rec.list_shells)
    monkeypatch.setattr(listeners_repo, "set_status", rec.set_listener)
    monkeypatch.setattr(listeners_repo, "list_for_session", rec.list_listeners)
    return rec


class Backend:
    def __init__(self, error=None):
        self.connecting = asyncio.Event()
        self.error = error

    async def open_stream(self, args):
        self.connecting.set()
        if self.error:
            raise self.error
        await asyncio.Event().wait()


class Runner(reverse_shell_mod.ReverseShellMixin):
    def __init__(self, host, error=None):
        self.session_id = "ses-1"
        self.server = SimpleNamespace(host=host)
        self.backend = Backend(error)
        self._listener_tasks = []
        self.events = []

    async def _event(self, *args):
        self.events.append(args)

    async def stop(self):
        for t in self._listener_tasks:
            t.cancel()
        return await asyncio.gather(*self._listener_tasks, return_exceptions=True)


async def test_each_remote_listener_names_its_own_machine(records):
    runners = [Runner("kali-a.example"), Runner("kali-b.example")]
    for lid, runner in zip(("ls-a", "ls-b"), runners, strict=True):
        records.add_listener(lid)
        await runner._open_remote_listener(4444, lid)
    records.add_listener("ls-local", "0.0.0.0:4450")
    records.shells = dict(reversed(records.shells.items()))
    try:
        rows = await open_footholds(None, "ses-1")
        assert {r.id: r.host for r in rows} == {"ls-a": "kali-a.example", "ls-b": "kali-b.example", "ls-local": ""}

        caught = records.shells[shells_repo.id_for_listener("ls-a")]
        caught.label, caught.remote_addr = "revsh 10.0.0.5:51000", "10.0.0.5:51000"
        rows = await open_footholds(None, "ses-1")
        assert [(r.kind, r.host) for r in rows] == [
            ("reverse shell", "10.0.0.5"), ("listener", "kali-a.example"), ("listener", "kali-b.example"),
            ("listener", "")]
    finally:
        for runner in runners:
            await runner.stop()


async def test_a_run_stopped_while_the_listener_connects_leaves_nothing_open(records):
    records.add_listener("ls-a")
    runner = Runner("kali-a.example")
    await runner._open_remote_listener(4444, "ls-a")
    await asyncio.wait_for(runner.backend.connecting.wait(), 5)
    assert records.listeners["ls-a"].status == "listening"
    results = await runner.stop()
    assert isinstance(results[0], asyncio.CancelledError)
    assert records.listeners["ls-a"].status == "closed"
    assert [sh.status for sh in records.shells.values()] == ["closed"]
    assert runner.events == []


async def test_a_listener_that_cannot_start_is_closed_and_says_why(records):
    records.add_listener("ls-a")
    runner = Runner("kali-a.example", RuntimeError("no container"))
    await runner._open_remote_listener(4444, "ls-a")
    await asyncio.wait_for(runner._listener_tasks[0], 5)
    assert records.listeners["ls-a"].status == "closed"
    assert [sh.status for sh in records.shells.values()] == ["closed"]
    assert "no container" in runner.events[0][2]


async def test_the_model_is_told_which_machine(monkeypatch):
    async def book(*args, **kwargs):
        return None

    monkeypatch.setattr(narrative_mod, "book_session_call", book)

    class Llm:
        cfg = LlmSettings(provider="moonshot", model="kimi-k3")

        async def complete(self, messages):
            self.messages = messages
            return {"content": json.dumps({"executive_summary": "x", "findings": {}})}

    session = SimpleNamespace(id="ses-1", name="S", client="C", scope=[], targets=[], roe="", kind="network")
    listener = SimpleNamespace(id="ls-a", bind="0.0.0.0:4444", created_at="t")
    named = SimpleNamespace(kind="file", host="10.0.0.5", location="10.0.0.5:/tmp/x.sh", note=None)
    bare = SimpleNamespace(kind="file", host=None, location="/tmp/y.sh", note=None)
    llm = Llm()
    await narrative_mod.write_narrative(llm, session, [], [], [], left_on_target=[
        listener_row(listener, "kali-a.example"), listener_row(listener), named, bare])
    sent = json.loads(llm.messages[-1]["content"].split("\n", 1)[1])
    assert [x["where"] for x in sent["left_on_target"]] == [
        "0.0.0.0:4444 (kali-a.example)", "0.0.0.0:4444", "10.0.0.5:/tmp/x.sh", "/tmp/y.sh"]
