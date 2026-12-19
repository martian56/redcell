"""Executors learn the id of a reverse shell they just caught (issue #433):
a read-only list_shells tool and a note appended to the triggering tool result."""

import pytest
from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import caught
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.tools import EXECUTOR_TOOLS, ORCHESTRATOR_TOOLS
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo


def _names(ts):
    return {t["function"]["name"] for t in ts}


def test_list_shells_exposed_to_both_tiers():
    assert "list_shells" in _names(ORCHESTRATOR_TOOLS)
    assert "list_shells" in _names(EXECUTOR_TOOLS)


async def _session():
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "caught", "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        return ses.id


@pytest.mark.asyncio
async def test_list_shells_returns_running_reverse_shells():
    sid = await _session()
    async with session_scope() as s:
        running = await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh a",
                                               "status": "running", "remote_addr": "10.0.0.5:4001", "pty": True})
        await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh b",
                                     "status": "closed", "remote_addr": "10.0.0.6:4002", "pty": True})
        await shells_repo.create(s, {"session_id": sid, "kind": "tool", "label": "web",
                                     "status": "running", "pty": False})
        running_id = running.id

    r = LiveRunner(Bus(settings.redis_url), "run-ls")
    r.session_id = sid
    res = await r._list_shells({})
    assert res["count"] == 1
    assert res["shells"][0]["id"] == running_id
    assert res["shells"][0]["remote"] == "10.0.0.5:4001"


@pytest.mark.asyncio
async def test_caught_note_names_new_shells_then_stops_repeating():
    sid = await _session()
    caught.clear(sid)
    r = LiveRunner(Bus(settings.redis_url), "run-note")
    r.session_id = sid

    assert r._caught_shells_note() == ""

    caught.record(sid, "sh-abc", "10.0.0.5:4444")
    note = r._caught_shells_note()
    assert "sh-abc" in note
    assert "10.0.0.5:4444" in note
    assert "shell_exec" in note and "list_shells" in note

    assert r._caught_shells_note() == ""

    caught.record(sid, "sh-def", "10.0.0.6:4444")
    second = r._caught_shells_note()
    assert "sh-def" in second
    assert "sh-abc" not in second


def test_caught_registry_clear_and_cap():
    sid = "ses-cap"
    caught.clear(sid)
    for i in range(130):
        caught.record(sid, f"sh-{i}", f"10.0.0.1:{i}")
    rows = caught.recent(sid)
    assert len(rows) == 100
    assert rows[-1]["id"] == "sh-129"
    caught.clear(sid)
    assert caught.recent(sid) == []
