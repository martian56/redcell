"""Operator messages and executor reports outlive a failed model call, a finish and a worker restart."""

import asyncio
import json

import pytest
from langgraph.checkpoint.memory import MemorySaver
from redcell_core import steer
from redcell_core.db import session_scope
from redcell_core.engine import checkpoint
from redcell_core.repositories import agents as agents_repo
from test_context_records import _call, _fresh_redis, _live, _Llm, _run  # noqa: F401


class _DownLlm(_Llm):
    async def complete(self, messages, tools=None, tool_choice="auto"):
        self.seen.append(list(messages))
        raise RuntimeError("the model is down")


@pytest.fixture(autouse=True)
def saver(monkeypatch):
    memory = MemorySaver()

    async def checkpointer():
        return memory

    monkeypatch.setattr(checkpoint, "get_checkpointer", checkpointer)
    return memory


def _finish():
    return _call("finish", summary="done")


def _count(messages, text):
    return json.dumps(messages).count(text)


async def _executor(rid, name, status, outcome=None, role="executor"):
    async with session_scope() as s:
        return (await agents_repo.add(s, {"run_id": rid, "name": name, "role": role, "status": status, "calls": 0,
                                          "objective": f"objective of {name}", "outcome": outcome})).id


async def test_a_failed_model_call_keeps_the_message_and_the_report():
    _, rid = await _run()
    await steer.push_steer(rid, "look at the upload form")
    first = await _live(rid, _DownLlm())
    await first._keep_report("web", {"summary": "found an admin panel"})
    with pytest.raises(RuntimeError):
        await first._orchestrate()
    assert [d["text"] for d in await steer.read_steer(rid)] == ["look at the upload form"]

    resumed = await _live(rid, _Llm(_finish()))
    await resumed._orchestrate()
    seen = resumed.llm.seen[0]
    assert _count(seen, "look at the upload form") == 1 and _count(seen, "found an admin panel") == 1
    assert await steer.read_steer(rid) == [] and await steer.kept_reports(rid) == []


async def test_a_message_is_removed_after_the_step_is_saved(saver):
    _, rid = await _run()
    await steer.push_steer(rid, "look at the upload form")
    r = await _live(rid, _Llm(_call("run_facts"), _finish()))
    states = []

    async def facts():
        saved = await saver.aget({"configurable": {"thread_id": rid}})
        states.append((_count(saved["channel_values"]["messages"], "look at the upload form"),
                       await steer.read_steer(rid)))
        return {"ok": True}

    r._run_facts = facts
    await r._orchestrate()
    assert states == [(1, [])]
    assert _count(r.llm.seen[1], "look at the upload form") == 1


async def test_a_saved_message_that_is_still_queued_is_not_read_twice(monkeypatch):
    _, rid = await _run()
    await steer.push_steer(rid, "look at the upload form")
    r = await _live(rid, _Llm(_call("run_facts"), _finish()))

    async def lost(*args):
        return None

    with monkeypatch.context() as m:
        m.setattr(steer, "ack_steer", lost)
        await r._orchestrate()
    assert _count(r.llm.seen[1], "look at the upload form") == 1


async def test_finish_reads_a_message_that_came_while_it_waited():
    _, rid = await _run()
    r = await _live(rid, _Llm(_finish(), _finish()))
    release = asyncio.Event()

    async def executor():
        await release.wait()
        await r._keep_report("web", {"summary": "the login is weak"})

    task = asyncio.create_task(executor())
    r._executor_tasks.add(task)
    task.add_done_callback(r._executor_tasks.discard)
    run = asyncio.create_task(r._orchestrate())
    while not r.llm.seen:
        await asyncio.sleep(0.01)
    await steer.push_steer(rid, "also test the blog")
    release.set()
    await asyncio.wait_for(run, 20)
    assert len(r.llm.seen) == 2
    assert _count(r.llm.seen[1], "also test the blog") == 1 and _count(r.llm.seen[1], "the login is weak") == 1
    assert "The operator wrote a message" in json.dumps(r.llm.seen[1])
    assert await steer.read_steer(rid) == [] and await steer.kept_reports(rid) == []


async def test_a_restart_names_the_executors_it_lost_once():
    _, rid = await _run()
    running = await _executor(rid, "scanner", "running")
    await _executor(rid, "stopped", "idle", agents_repo.STOPPED_EARLY)
    await _executor(rid, "finished", "done", "all good")
    await _executor(rid, "broken", "failed", "TypeError")
    r = await _live(rid, _DownLlm())
    with pytest.raises(RuntimeError):
        await r._orchestrate()

    again = await _live(rid, _Llm(_finish()))
    await again._orchestrate()
    seen = again.llm.seen[0]
    assert _count(seen, "scanner: objective of scanner") == 1 and _count(seen, "stopped: objective of stopped") == 1
    assert _count(seen, "objective of finished") == 0 and _count(seen, "objective of broken") == 0
    async with session_scope() as s:
        row = await agents_repo.get(s, running)
        assert (row.status, row.outcome) == ("idle", agents_repo.LOST) and row.finished_at

    later = await _live(rid, _Llm(_finish()))
    await later._orchestrate()
    assert _count(later.llm.seen[0], "were stopped before they could report") == 1


async def test_reports_given_by_await_executors_are_kept_until_that_step_is_saved():
    _, rid = await _run()
    r = await _live(rid)
    await r._keep_report("web", {"summary": "found an admin panel"})
    pending = _call("await_executors")
    out = await r._act({"messages": [], "pending": pending})
    assert "found an admin panel" in out["messages"][-1]["content"]
    assert len(await steer.kept_reports(rid)) == 1
    await r._settle(out)
    assert await steer.kept_reports(rid) == []


async def test_messages_queued_before_ids_existed_are_read_and_removed():
    _, rid = await _run()
    await steer._r.rpush(f"steer:{rid}", json.dumps({"text": "old"}), "plain")
    queued = await steer.read_steer(rid)
    assert [d["text"] for d in queued] == ["old", "plain"]
    await steer.ack_steer(rid, [queued[0]["id"]])
    assert [d["text"] for d in await steer.read_steer(rid)] == ["plain"]


async def test_a_stored_report_is_not_also_named_as_lost():
    _, rid = await _run()
    aid = await _executor(rid, "web", "running")
    before = await _live(rid)
    await before._keep_report("web", {"summary": "the login is weak"}, aid)
    r = await _live(rid)
    await r._restore_handoffs(None)
    assert [e["id"] for e in r._executor_reports] == [aid] and r._lost_executors == []
    async with session_scope() as s:
        row = await agents_repo.get(s, aid)
        assert (row.status, row.outcome) == ("done", "the login is weak") and row.finished_at


async def test_a_lost_executor_redis_did_not_keep_is_found_after_the_run_completed(monkeypatch):
    _, rid = await _run()
    aid = await _executor(rid, "scanner", "running")

    async def refused(*args):
        return False

    r = await _live(rid)
    with monkeypatch.context() as m:
        m.setattr(steer, "keep_report", refused)
        await r._restore_handoffs(None)
    async with session_scope() as s:
        await agents_repo.close_open(s, rid, "done")
        assert [row.id for row in await agents_repo.unreported(s, rid)] == [aid]
