"""An error while a run is loading ends the run as failed instead of leaving it running."""

import asyncio
from types import SimpleNamespace

import pytest
from cryptography.fernet import InvalidToken
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.execution import SimBackend
from redcell_core.engine.runner import LiveRunner
from redcell_core.models import Session
from redcell_core.repositories import agents as agents_repo
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import notifications as notifications_repo
from redcell_core.repositories import runs as runs_repo
from sqlalchemy import delete, update
from sqlalchemy.exc import OperationalError
from test_objective_mode import ScriptLLM, _call, _cleanup, _msg, _session_run


class ClosableBackend(SimBackend):
    closed = False

    async def close(self):
        self.closed = True


@pytest.fixture
def sent(monkeypatch):
    out = []

    async def notify(s, **kw):
        out.append(kw)

    monkeypatch.setattr(notifications_repo, "notify", notify)
    return out


async def _run(rid):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, rid)
    runner.llm, runner.backend = ScriptLLM([]), ClosableBackend()
    await asyncio.wait_for(runner.run(), timeout=30)
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        said = [m.text for m in await chat_repo.list_for_run(s, rid)]
        root = await agents_repo.root(s, rid)
    return runner, run, said, root


@pytest.mark.parametrize("step,error,words", [
    ("_load", InvalidToken(), "could not be decrypted"),
    ("_load", OperationalError("SELECT secret", {"id": "x"}, Exception("gone")), "the database returned an error"),
    ("_announce_engagement", RuntimeError("no announcement"), "no announcement"),
    ("_seed_targets", RuntimeError("bad target"), "bad target"),
    ("_adopt_kept_vpn", RuntimeError("tunnel lost"), "tunnel lost"),
])
async def test_an_error_while_loading_fails_the_run(monkeypatch, sent, step, error, words):
    async def broken(self):
        raise error

    monkeypatch.setattr(LiveRunner, step, broken)
    sid, rid = await _session_run("Assess the shop.")
    try:
        runner, run, said, root = await _run(rid)
        assert run.status == "failed"
        assert run.failure_reason.startswith("The run could not start: ") and words in run.failure_reason
        assert len(said) == 1 and words in said[0] and said[0].endswith("press Resume.")
        assert "SELECT" not in said[0] + run.failure_reason
        assert root is None or root.status == "failed"
        assert runner.backend.closed
        assert [(n["kind"], n["link"]) for n in sent] == [("run_failed", f"sessions/{sid}")]
    finally:
        await _cleanup(sid)


async def test_a_run_whose_session_was_deleted_fails(sent):
    sid, rid = await _session_run("Assess the shop.")
    async with session_scope() as s:
        await s.execute(delete(Session).where(Session.id == sid))
    try:
        _, run, _, _ = await _run(rid)
        assert run.status == "failed" and "no longer exists" in run.failure_reason
    finally:
        await _cleanup(sid)


async def test_a_kept_vpn_container_survives_a_loading_error(monkeypatch, sent):
    async def broken(self):
        raise RuntimeError("bad target")

    monkeypatch.setattr(LiveRunner, "_seed_targets", broken)
    sid, rid = await _session_run("Assess the shop.")
    monkeypatch.setattr(runner_mod, "get_vpn_keeper", lambda: SimpleNamespace(kept_session_ids=lambda: {sid}))
    try:
        runner, run, _, _ = await _run(rid)
        assert run.status == "failed" and not runner.backend.closed
    finally:
        await _cleanup(sid)


async def test_a_run_marked_as_failed_elsewhere_stops_and_stays_failed(sent):
    sid, rid = await _session_run("Assess the shop.")

    class FailedMeanwhile(ScriptLLM):
        async def complete(self, messages, tools=None, tool_choice="auto"):
            async with session_scope() as s:
                await runs_repo.set_failed(s, rid, "The worker behind this run is gone.")
            return await super().complete(messages, tools, tool_choice)

    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, rid)
    runner.llm = FailedMeanwhile([_msg(_call("decide_objective", objective_driven=False))])
    runner.backend = ClosableBackend()
    try:
        await asyncio.wait_for(runner.run(), timeout=30)
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
        assert (run.status, run.failure_reason) == ("failed", "The worker behind this run is gone.")
        assert sent == []
    finally:
        await _cleanup(sid)


async def _pointing_at_a_missing(column):
    sid, rid = await _session_run("Assess the shop.")
    async with session_scope() as s:
        await s.execute(update(Session).where(Session.id == sid).values({column: "gone"}))
    return sid, rid


@pytest.mark.parametrize("column,words", [
    ("proxy_id", "proxy"),
    ("server_id", "server"),
])
async def test_a_run_whose_proxy_or_server_was_deleted_fails_instead_of_leaving_the_host(sent, column, words):
    sid, rid = await _pointing_at_a_missing(column)
    try:
        runner, run, said, _ = await _run(rid)
        assert run.status == "failed"
        assert f"The {words} picked for this session no longer exists" in run.failure_reason
        assert len(said) == 1 and said[0].endswith("press Resume.")
    finally:
        await _cleanup(sid)
