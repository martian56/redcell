"""Startup reconciliation of stale reverse shells and listeners (issue #432)."""

import asyncio

from redcell_core.db import session_scope
from redcell_core.engine import live as live_mod
from redcell_core.engine.engagement import FULL, EngagementMode, clear_run_mode
from redcell_core.engine.listeners import ListenerManager
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo


async def _session_with_run(name: str):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Post-Exploitation", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
        ses.active_run_id = run.id
        return ses.id, run.id


async def test_close_stale_reverse_marks_dead_and_keeps_live():
    sid, _ = await _session_with_run("stale-shells")
    async with session_scope() as s:
        dead = await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh a",
                                            "status": "running", "remote_addr": "10.0.0.5:4001", "pty": True})
        live = await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "revsh b",
                                            "status": "running", "remote_addr": "10.0.0.6:4002", "pty": True})
        tool = await shells_repo.create(s, {"session_id": sid, "kind": "tool", "label": "web",
                                            "status": "running", "pty": False})
        dead_id, live_id, tool_id = dead.id, live.id, tool.id

    async with session_scope() as s:
        closed = await shells_repo.close_stale_reverse(s, {live_id})
    assert dead_id in closed
    assert live_id not in closed
    assert tool_id not in closed

    async with session_scope() as s:
        assert (await shells_repo.get(s, dead_id)).status == "closed"
        assert (await shells_repo.get(s, live_id)).status == "running"
        assert (await shells_repo.get(s, tool_id)).status == "running"


async def test_close_stale_listeners_marks_dead_and_keeps_live():
    sid, _ = await _session_with_run("stale-listeners")
    async with session_scope() as s:
        dead = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4444",
                                               "status": "listening", "sessions_count": 2})
        starting = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4445",
                                                   "status": "starting", "sessions_count": 0})
        live = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4446",
                                               "status": "listening", "sessions_count": 0})
        already = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4447",
                                                  "status": "closed", "sessions_count": 0})
        dead_id, starting_id, live_id, already_id = dead.id, starting.id, live.id, already.id

    async with session_scope() as s:
        closed = await listeners_repo.close_stale(s, {live_id})
    assert {dead_id, starting_id} <= set(closed)
    assert live_id not in closed
    assert already_id not in closed

    async with session_scope() as s:
        assert (await listeners_repo.get(s, dead_id)).status == "closed"
        assert (await listeners_repo.get(s, starting_id)).status == "closed"
        assert (await listeners_repo.get(s, live_id)).status == "listening"
        assert (await listeners_repo.get(s, already_id)).status == "closed"


async def test_reconcile_uses_manager_live_ids(monkeypatch):
    sid, _ = await _session_with_run("reconcile")
    async with session_scope() as s:
        held_shell = await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "held",
                                                  "status": "running", "remote_addr": "10.0.0.9:5001", "pty": True})
        gone_shell = await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "gone",
                                                  "status": "running", "remote_addr": "10.0.0.9:5002", "pty": True})
        held_listener = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:5001",
                                                        "status": "listening", "sessions_count": 1})
        gone_listener = await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:5002",
                                                        "status": "listening", "sessions_count": 0})
        held_shell_id, gone_shell_id = held_shell.id, gone_shell.id
        held_listener_id, gone_listener_id = held_listener.id, gone_listener.id

    lm = ListenerManager(object())
    lm._live_shells.add(held_shell_id)
    lm._servers[held_listener_id] = object()
    monkeypatch.setattr(live_mod, "get_listener_manager", lambda: lm)

    result = await live_mod.reconcile_live_connections()
    assert gone_shell_id in result["shells"]
    assert held_shell_id not in result["shells"]
    assert gone_listener_id in result["listeners"]
    assert held_listener_id not in result["listeners"]

    async with session_scope() as s:
        assert (await shells_repo.get(s, held_shell_id)).status == "running"
        assert (await shells_repo.get(s, gone_shell_id)).status == "closed"
        assert (await listeners_repo.get(s, held_listener_id)).status == "listening"
        assert (await listeners_repo.get(s, gone_listener_id)).status == "closed"


async def test_run_facts_no_longer_offers_reconciled_connections(monkeypatch):
    sid, rid = await _session_with_run("facts-after-reconcile")
    async with session_scope() as s:
        await shells_repo.create(s, {"session_id": sid, "kind": "reverse", "label": "dead",
                                     "status": "running", "remote_addr": "10.0.0.5:4001", "pty": True})
        await listeners_repo.create(s, {"session_id": sid, "kind": "tcp", "bind": "0.0.0.0:4444",
                                        "status": "listening", "sessions_count": 1})

    lm = ListenerManager(object())
    monkeypatch.setattr(live_mod, "get_listener_manager", lambda: lm)
    await live_mod.reconcile_live_connections()

    r = LiveRunner(object(), rid)
    r.session_id = sid
    r._apply_engagement(EngagementMode(FULL, "Full", "run instruction"))
    try:
        facts = await r._run_facts()
    finally:
        clear_run_mode(rid)

    assert facts["listeners_open"] == []
    shells = facts["reverse_shells_caught"]["shells"]
    assert all(sh["status"] == "closed" for sh in shells)


async def test_listener_manager_tracks_and_releases_live_shells():
    lm = ListenerManager(object())
    assert lm.live_shell_ids() == set()
    lm._live_shells.add("sh-x")
    assert lm.live_shell_ids() == {"sh-x"}
    lm._live_shells.discard("sh-x")
    assert lm.live_shell_ids() == set()
    await asyncio.sleep(0)
