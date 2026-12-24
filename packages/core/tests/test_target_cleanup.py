"""Runs track what they put on a target and clean it up when they end (issue #455)."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.execution import ExecResult, SimBackend
from redcell_core.engine.reporting.generate import left_on_target_json
from redcell_core.engine.run.artifacts import cleanup_message, outstanding_note, upload_artifacts
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import target_artifacts as artifacts_repo

HOST = "10.0.0.5"
SHELL = f"http://{HOST}/hackable/uploads/webshell.php"


class TestUploadDetection:
    def test_multipart_upload_of_a_script_is_tracked(self):
        items = upload_artifacts(f"curl -s -F 'uploaded=@/tmp/webshell.php' -F Upload=Upload http://{HOST}/upload/")
        assert len(items) == 1
        assert items[0]["host"] == HOST and "webshell.php" in items[0]["location"]

    def test_put_of_a_script_gets_a_delete_cleanup(self):
        items = upload_artifacts(f"curl -T shell.jsp http://{HOST}/dav/shell.jsp")
        assert items[0]["check_url"] == f"http://{HOST}/dav/shell.jsp"
        assert items[0]["cleanup"].startswith("curl -s -X DELETE")

    def test_plain_requests_and_images_are_ignored(self):
        assert upload_artifacts(f"curl -s http://{HOST}/index.php") == []
        assert upload_artifacts(f"curl -F 'file=@cat.png' http://{HOST}/upload") == []
        assert upload_artifacts("curl -F 'file=@x.php' http://127.0.0.1:8000/upload") == []


def _row(**kw):
    base = {"id": "ta-1", "kind": "file", "host": HOST, "location": "/var/www/x.php", "description": "",
            "note": None, "status": "left", "created_at": "t"}
    return SimpleNamespace(**{**base, **kw})


def test_cleanup_message_lists_what_is_left():
    text = cleanup_message([_row(location="/tmp/a.sh")], [_row(note="no cleanup command was recorded")])
    assert "removed 1 item" in text and "/tmp/a.sh" in text
    assert "Still on the target (1)" in text and "no cleanup command was recorded" in text
    assert cleanup_message([], []) is None
    assert "\u2014" not in text and "\u2013" not in text


def test_outstanding_note_says_they_are_not_findings():
    note = outstanding_note([_row(description="web shell from run 1")])
    assert "ta-1" in note and "not report them as findings" in note
    assert outstanding_note([]) is None


def test_left_on_target_json():
    out = left_on_target_json([_row()])
    assert out[0]["location"] == "/var/www/x.php" and out[0]["status"] == "left"


class CleanupBackend:
    def __init__(self, gone=True, fail=()):
        self.commands = []
        self.gone = gone
        self.fail = fail

    async def start(self, on_status=None):
        return None

    async def close(self):
        return None

    async def run(self, command, on_output=None):
        self.commands.append(command)
        if "http_code" in command:
            return ExecResult(exit_code=0, output="404" if self.gone else "200")
        if any(f in command for f in self.fail):
            return ExecResult(exit_code=1, output="error")
        return ExecResult(exit_code=0, output="")


class StatusBackend:
    def __init__(self, code):
        self.code = code
        self.commands = []

    async def start(self, on_status=None):
        return None

    async def close(self):
        return None

    async def run(self, command, on_output=None):
        self.commands.append(command)
        if "http_code" in command:
            return ExecResult(exit_code=0, output=str(self.code))
        return ExecResult(exit_code=0, output="")


async def _session_run(instruction="Assess the app"):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "CleanT", "client": "C", "scope": [HOST],
                                             "targets": [f"http://{HOST}"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "instruction": instruction})
        return ses.id, run.id


async def _cleanup(sid):
    from redcell_core.models import Agent, AgentEdge, ChatMessage, Event, TargetArtifact
    from redcell_core.models import Run as _Run
    from redcell_core.models import Session as _Session
    from sqlalchemy import delete, select
    async with session_scope() as s:
        rids = list((await s.scalars(select(_Run.id).where(_Run.session_id == sid))).all())
        for m in (Agent, AgentEdge, ChatMessage, Event):
            await s.execute(delete(m).where(m.run_id.in_(rids)))
        await s.execute(delete(TargetArtifact).where(TargetArtifact.session_id == sid))
        await s.execute(delete(_Run).where(_Run.session_id == sid))
        await s.execute(delete(_Session).where(_Session.id == sid))


async def _runner(sid, rid, backend):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    r = LiveRunner(bus, rid)
    r.session_id, r.kind, r.scope = sid, "network", [HOST]
    r.backend = backend
    r._target_ready = True
    return r


async def _rows(sid):
    async with session_scope() as s:
        return {a.location: a for a in await artifacts_repo.list_for_session(s, sid)}


@pytest.mark.asyncio
async def test_cleanup_removes_verifies_and_reports_leftovers():
    sid, rid = await _session_run()
    backend = CleanupBackend(gone=True, fail=("useradd",))
    r = await _runner(sid, rid, backend)
    try:
        shell = await r._record_target_artifact({
            "kind": "file", "location": SHELL, "description": "PHP web shell",
            "cleanup": f"curl -s '{SHELL}?cmd=rm%20webshell.php'", "check_url": SHELL})
        assert shell["status"] == "present" and shell["id"].startswith("ta-")
        again = await r._record_target_artifact({"location": SHELL})
        assert again["id"] == shell["id"]
        await r._record_target_artifact({"kind": "account", "host": HOST, "location": "redcell_tmp",
                                         "description": "local user", "cleanup": f"ssh root@{HOST} userdel x useradd"})
        await r._record_target_artifact({"kind": "file", "host": HOST, "location": "/tmp/linpeas.sh"})
        done = await r._record_target_artifact({"kind": "file", "host": HOST, "location": "/tmp/gone.sh"})
        marked = await r._record_target_artifact({"id": done["id"], "status": "removed"})
        assert marked["status"] == "removed"

        await r._cleanup_target()
        rows = await _rows(sid)
        assert rows[SHELL].status == "removed" and "404" in rows[SHELL].note
        assert rows["redcell_tmp"].status == "left" and "exited 1" in rows["redcell_tmp"].note
        assert rows["/tmp/linpeas.sh"].status == "left"
        assert rows["/tmp/gone.sh"].status == "removed"
        assert any("rm%20webshell.php" in c for c in backend.commands)

        async with session_scope() as s:
            chat = await chat_repo.list_for_run(s, rid)
        text = chat[-1].text
        assert "removed 1 item" in text and "Still on the target (2)" in text
        assert "redcell_tmp" in text and "/tmp/linpeas.sh" in text

        before = len(backend.commands)
        await r._cleanup_target()
        assert len(backend.commands) == before
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_cleanup_that_leaves_the_file_reachable_is_reported():
    sid, rid = await _session_run()
    r = await _runner(sid, rid, CleanupBackend(gone=False))
    try:
        await r._record_target_artifact({"location": SHELL, "cleanup": f"curl -s '{SHELL}?cmd=rm'",
                                         "check_url": SHELL})
        await r._cleanup_target()
        row = (await _rows(sid))[SHELL]
        assert row.status == "left" and "still returns HTTP 200" in row.note
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_cleanup_only_404_or_410_counts_as_removed():
    sid, rid = await _session_run()
    try:
        for code in (200, 302, 403, 500):
            r = await _runner(sid, rid, StatusBackend(code))
            # No cleanup command: only the check URL decides.
            status, note = await r._remove_artifact(_row(cleanup=None, check_url=SHELL, note=None))
            assert status == artifacts_repo.LEFT and str(code) in note, (code, note)
            # With a cleanup command that exits 0: an unconfirmed code must not count as removed.
            status, note = await r._remove_artifact(_row(cleanup=f"curl -s '{SHELL}?cmd=rm'", check_url=SHELL,
                                                         note=None))
            assert status == artifacts_repo.LEFT and str(code) in note, (code, note)
        for code in (404, 410):
            r = await _runner(sid, rid, StatusBackend(code))
            status, note = await r._remove_artifact(_row(cleanup=None, check_url=SHELL, note=None))
            assert status == artifacts_repo.REMOVED and str(code) in note, (code, note)
            status, note = await r._remove_artifact(_row(cleanup=f"curl -s '{SHELL}?cmd=rm'", check_url=SHELL,
                                                         note=None))
            assert status == artifacts_repo.REMOVED and str(code) in note, (code, note)
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_no_answer_from_the_check_url_is_not_proof_of_removal():
    r = await _runner("s1", "r1", StatusBackend("000"))
    status, note = await r._remove_artifact(_row(cleanup=f"curl -s '{SHELL}?cmd=rm'", check_url=SHELL))
    assert status == artifacts_repo.LEFT and "not confirmed" in note and "did not answer" in note


@pytest.mark.asyncio
async def test_check_accepts_a_self_signed_certificate():
    backend = StatusBackend(404)
    r = await _runner("s1", "r1", backend)
    assert await r._http_status("https://10.0.0.5/x.php") == 404
    assert backend.commands[-1].startswith("curl -sk ")


@pytest.mark.asyncio
async def test_unconfirmed_removal_still_says_no_cleanup_command_was_recorded():
    for code in (200, 500):
        r = await _runner("s1", "r1", StatusBackend(code))
        status, note = await r._remove_artifact(_row(cleanup=None, check_url=SHELL))
        assert status == artifacts_repo.LEFT and f"HTTP {code}" in note
        assert "no cleanup command was recorded" in note


@pytest.mark.asyncio
async def test_out_of_scope_cleanup_is_not_run():
    sid, rid = await _session_run()
    backend = CleanupBackend()
    r = await _runner(sid, rid, backend)

    async def block(cmd):
        return {"error": "out of scope"}

    r._command_scope_block = block
    try:
        await r._record_target_artifact({"location": "/x.php", "host": HOST,
                                         "cleanup": "curl -s http://203.0.113.9/x?rm"})
        await r._cleanup_target()
        assert backend.commands == []
        assert "outside the engagement scope" in (await _rows(sid))["/x.php"].note
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_uploads_from_commands_are_tracked_and_shown_to_the_next_run():
    sid, rid = await _session_run()
    r = await _runner(sid, rid, CleanupBackend())
    try:
        await r._track_uploads(f"curl -F 'uploaded=@shell.php' http://{HOST}/upload/", "web")
        await r._track_uploads(f"curl -F 'uploaded=@shell.php' http://{HOST}/upload/", "web")
        await r._track_uploads("curl -F 'uploaded=@shell.php' http://198.51.100.7/upload/", "web")
        rows = await _rows(sid)
        assert len(rows) == 1
        progress = await r._prior_progress()
        assert "shell.php" in progress and "not report them as findings" in progress
        facts = await r._run_facts()
        assert facts["target_changes_still_present"][0]["host"] == HOST
    finally:
        await _cleanup(sid)


def _call(name, cid, **args):
    return {"id": cid, "name": name, "arguments": json.dumps(args)}


def _msg(*calls):
    return {"role": "assistant", "content": "", "tool_calls": list(calls)}


class ScriptLLM:
    def __init__(self, script, on_call=None):
        self.script = list(script)
        self.on_call = on_call
        self.calls = 0

    async def complete(self, messages, tools=None, tool_choice="auto"):
        self.calls += 1
        if self.on_call:
            await self.on_call(self.calls)
        if not self.script:
            return _msg(_call("finish", "cf", summary="done"))
        return self.script.pop(0)


class RecordingSim(SimBackend):
    def __init__(self):
        self.commands = []

    async def run(self, command, on_output=None):
        self.commands.append(command)
        return ExecResult(exit_code=0, output="")


async def _drive(rid, llm):
    from redcell_core.config import settings as _s
    _s.checkpoint_enabled = False
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, rid)
    runner.llm = llm
    backend = RecordingSim()
    runner.backend = backend
    await asyncio.wait_for(runner.run(), timeout=60)
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        chat = await chat_repo.list_for_run(s, rid)
    return run, chat, backend


_TRACK = {"kind": "file", "location": SHELL, "description": "web shell",
          "cleanup": f"curl -s '{SHELL}?cmd=rm%20webshell.php'"}


@pytest.mark.asyncio
async def test_an_objective_run_cleans_up_after_the_result():
    sid, rid = await _session_run("Buy the hidden item at http://10.0.0.5 and report the flag.")
    llm = ScriptLLM([
        _msg(_call("decide_objective", "c0", objective_driven=True, objective="Get the flag.")),
        _msg(_call("record_target_artifact", "c1", **_TRACK),
             _call("objective_met", "c2", result="THM{x}", steps=["Uploaded a shell", "Read the flag"])),
    ])
    try:
        run, chat, backend = await _drive(rid, llm)
        assert run.status == "completed"
        texts = [m.text for m in chat if m.role == "assistant"]
        assert texts[-2].startswith("Result: THM{x}")
        assert "removed 1 item" in texts[-1]
        assert any("rm%20webshell.php" in c for c in backend.commands)
        assert (await _rows(sid))[SHELL].status == "removed"
    finally:
        await _cleanup(sid)


@pytest.mark.asyncio
async def test_an_operator_stop_still_cleans_up():
    sid, rid = await _session_run()

    async def stop_after_first(n):
        if n == 2:
            async with session_scope() as s:
                await runs_repo.set_status(s, rid, "stopped")

    llm = ScriptLLM([
        _msg(_call("decide_objective", "c0", objective_driven=False)),
        _msg(_call("record_target_artifact", "c1", **_TRACK)),
        _msg(_call("finish", "c2", summary="should not be reached")),
    ], on_call=stop_after_first)
    try:
        run, chat, backend = await _drive(rid, llm)
        assert run.status == "stopped"
        assert any("rm%20webshell.php" in c for c in backend.commands)
        assert "removed 1 item" in [m.text for m in chat if m.role == "assistant"][-1]
    finally:
        await _cleanup(sid)
