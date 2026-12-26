"""Stopping a run posts what was found, what was left and what is still open."""

from types import SimpleNamespace

from redcell_core.db import session_scope
from redcell_core.engine.run.stopping import stop_message
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import loot as loot_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import shells as shells_repo
from redcell_core.repositories import target_artifacts as artifacts_repo
from test_objective_mode import ScriptLLM, _call, _cleanup, _drive, _msg, _session_run

PLAN = [{"title": "Map the app", "status": "done"}, {"title": "Test the upload form", "status": "pending"}]


class StoppingLLM(ScriptLLM):
    def __init__(self, rid, script):
        super().__init__(script)
        self.rid = rid

    async def complete(self, messages, tools=None, tool_choice="auto"):
        out = await super().complete(messages, tools, tool_choice)
        if not self.script:
            async with session_scope() as s:
                await runs_repo.set_status(s, self.rid, "stopped")
        return out


async def _fill(sid, rid):
    async with session_scope() as s:
        await findings_repo.create(s, {"session_id": sid, "run_id": rid, "title": "Command injection",
                                       "severity": "critical", "location": "/exec", "status": "confirmed"})
        await findings_repo.create(s, {"session_id": sid, "run_id": "run-earlier", "title": "Old issue",
                                       "severity": "low", "location": "/old", "status": "confirmed"})
        await loot_repo.create(s, {"session_id": sid, "kind": "credential", "label": "db", "value": "x"})
        await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh", "status": "running",
                                     "remote_addr": "10.0.0.5:51000"})
        await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "waiting", "status": "running"})
        await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4444",
                                        "status": "listening", "sessions_count": 1})
        await artifacts_repo.create(s, {"session_id": sid, "run_id": rid, "kind": "file", "host": "10.0.0.5",
                                        "location": "/tmp/x.sh", "source": "agent", "status": "present"})


async def _stopped_run(instruction, decision):
    sid, rid = await _session_run(instruction)
    await _fill(sid, rid)
    llm = StoppingLLM(rid, [decision, _msg(_call("update_plan", "c1", tasks=PLAN))])
    try:
        run, chat = await _drive(rid, llm)
    finally:
        await _cleanup(sid)
    return run, [m.text for m in chat if m.role == "assistant"]


async def test_a_stopped_run_says_what_was_found_left_and_still_open():
    run, said = await _stopped_run("Assess the shop.", _msg(_call("decide_objective", objective_driven=False)))
    assert run.status == "stopped" and len(said) == 2
    closing, cleanup = said
    assert closing.startswith("You stopped this run.\nFound: 1 finding in this run.\n- Command injection (critical)")
    assert "Old issue" not in closing and "1 loot entry" in closing
    assert "Not finished:\n- Test the upload form" in closing and "Map the app" not in closing
    assert "from 10.0.0.5:51000" in closing and "listener on 0.0.0.0:4444" in closing
    assert closing.count("- shell ") == 1 and "1 tracked change." in closing
    assert "Still on the target (1)" in cleanup and "/tmp/x.sh" in cleanup


async def test_a_stopped_objective_run_lists_its_tasks_once():
    _, said = await _stopped_run("Capture the flag.", _msg(_call("decide_objective", objective_driven=True,
                                                                  objective="Capture the flag.")))
    assert said[0].startswith("Objective not met: Capture the flag.") and "Test the upload form" in said[0]
    assert said[1].startswith("You stopped this run.") and "Test the upload form" not in said[1]


def test_an_early_stop_is_still_answered():
    text = stop_message([], 0, [], [], 0, [])
    assert "no findings in this run" in text and "No task plan was written" in text
    assert "No reverse shell or listener was open." in text and "no tracked changes" in text


def test_long_lists_are_cut():
    findings = [SimpleNamespace(title=f"F{i}", severity="low") for i in range(7)]
    text = stop_message(findings, 0, [], [], 0, [{"title": f"T{i}", "status": "pending"} for i in range(10)])
    assert text.count("- F") == 5 and text.count("- T") == 8 and text.count("- and 2 more") == 2
