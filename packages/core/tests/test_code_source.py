"""A code review stops with a clear message when there is no source to review."""

import asyncio
from types import SimpleNamespace

import pytest
from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine.execution import ExecResult, SimBackend
from redcell_core.engine.run.support import SourceError, hide_url_login, normalize_source
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo

DENIED = "Cloning into '/src'...\nfatal: could not read Username for 'https://github.com': terminal prompts disabled\n"


class _Backend(SimBackend):
    def __init__(self, clone=0, clone_output="Cloning into '/src'...\n", files="/src/app.py\n"):
        self.clone, self.clone_output, self.files = clone, clone_output, files
        self.commands, self.started = [], False

    async def start(self, on_status=None):
        self.started = True

    async def run(self, command, on_output=None):
        self.commands.append(command)
        if "git clone" in command:
            return ExecResult(exit_code=self.clone, output=self.clone_output)
        if command.startswith("find /src"):
            return ExecResult(exit_code=0, output=self.files)
        return ExecResult(exit_code=0, output="")


class _Llm:
    cfg = SimpleNamespace(provider="moonshot", model="kimi-k3", api_key="")
    fallbacks: list = []

    def __init__(self):
        self.calls = 0

    async def complete(self, messages, tools=None, tool_choice="auto"):
        self.calls += 1
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "name": "finish", "arguments": '{"summary": "Nothing found."}'}]}


async def _review(monkeypatch, source, backend):
    monkeypatch.setattr(settings, "checkpoint_enabled", False)
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Review", "client": "", "kind": "code", "source": source,
                                             "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running", "phase": "Recon",
                                         "model": "kimi-k3", "provider": "moonshot"})
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    r = LiveRunner(bus, run.id)
    r.llm, r.backend = _Llm(), backend
    await asyncio.wait_for(r.run(), timeout=60)
    async with session_scope() as s:
        done = await runs_repo.get(s, run.id)
        chat = [m.text for m in await chat_repo.list_for_run(s, run.id)]
    return r, done, chat


async def test_a_failed_clone_fails_the_run(monkeypatch):
    r, run, chat = await _review(monkeypatch, "https://github.com/acme/private", _Backend(128, DENIED))
    assert run.status == "failed" and "could not read Username" in run.failure_reason
    assert "could not be cloned" in chat[-1] and r.llm.calls == 0


async def test_an_empty_folder_fails_the_run(monkeypatch):
    _, run, chat = await _review(monkeypatch, "/srv/typo", _Backend(files=""))
    assert run.status == "failed" and "/srv/typo is empty or does not exist on this host" in run.failure_reason
    assert "/srv/typo" in chat[-1]


async def test_a_source_that_cannot_be_used_fails_before_the_container_starts(monkeypatch):
    backend = _Backend()
    _, run, _ = await _review(monkeypatch, "https://github.com/acme/app$(id)", backend)
    assert run.status == "failed" and "not allowed" in run.failure_reason
    assert not backend.started and backend.commands == []


async def test_a_repository_without_a_scheme_is_cloned(monkeypatch):
    backend = _Backend()
    _, run, _ = await _review(monkeypatch, "github.com/acme/app", backend)
    assert run.status == "completed"
    assert "-- https://github.com/acme/app /src" in backend.commands[0]


async def test_an_empty_folder_on_a_remote_server_names_the_server():
    r = LiveRunner(object(), "run-src")
    r.source, r.server, r.backend = "/home/me/app", SimpleNamespace(name="edge"), _Backend(files="")
    with pytest.raises(SourceError, match="on the execution server edge"):
        await r._prepare_source()


async def test_a_folder_with_only_dangling_links_is_empty():
    class Dangling(_Backend):
        async def run(self, command, on_output=None):
            self.files = "" if "-xtype f" in command and "-type l" not in command else "/src/gone\n"
            return await super().run(command, on_output)

    r = LiveRunner(object(), "run-src")
    r.source, r.server, r.backend = "/srv/app", None, Dangling()
    with pytest.raises(SourceError, match="is empty or does not exist"):
        await r._prepare_source()


@pytest.mark.parametrize("url", ["https://user:hunter2@example.com/a/b",
                                 "https://dev@example.test:hunter2@git.example.test/acme/app"])
async def test_a_login_in_the_url_is_not_repeated(monkeypatch, url):
    r = LiveRunner(object(), "run-src")
    r.source = url
    r.backend = _Backend(128, f"fatal: could not read from '{url}'\n")
    logged = []

    async def event(source, typ, text):
        logged.append(text)

    monkeypatch.setattr(r, "_event", event)
    with pytest.raises(SourceError) as failed:
        await r._prepare_source()
    assert "hunter2" not in str(failed.value) + " ".join(logged)


@pytest.mark.parametrize(("typed", "used"), [
    ("github.com/acme/app", "https://github.com/acme/app"), (" gitlab.com/a/b.git ", "https://gitlab.com/a/b.git"),
    ("https://github.com/acme/app", "https://github.com/acme/app"), ("/srv/app", "/srv/app"),
    ("C:\\code\\app", "C:\\code\\app"), (None, "")])
def test_only_a_bare_address_gets_a_scheme(typed, used):
    assert normalize_source(typed) == used


@pytest.mark.parametrize(("shown", "hidden"), [
    ("https://user:pa/ss@git.example.test/acme/app", "https://git.example.test/acme/app"),
    ("https://user:p@ss@git.example.test/acme/app", "https://git.example.test/acme/app"),
    ("https://token@git.example.test/acme/app", "https://git.example.test/acme/app"),
    ("https://git.example.test/acme/app", "https://git.example.test/acme/app")])
def test_a_login_is_hidden_even_with_a_slash_in_the_password(shown, hidden):
    assert hide_url_login(shown) == hidden
