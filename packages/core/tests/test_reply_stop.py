"""The operator stops one reply. The reply to the next message is never touched."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from redcell_core import steer
from redcell_core.engine.planning import runner as planning_runner
from redcell_core.engine.planning.runner import STOPPED_NOTE, PlanningRunner
from redcell_core.repositories.chat_queue import before

RUN = "run-1"


class _Redis:
    def __init__(self):
        self.values = {}

    async def set(self, key, value, ex=None):
        self.values[key] = value

    async def get(self, key):
        return self.values.get(key)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    client = _Redis()
    monkeypatch.setattr(steer, "_r", client)
    monkeypatch.setattr(steer, "REPLY_STOP_POLL", 0.01)
    return client


async def test_a_stop_cancels_the_work_in_progress():
    cancelled = asyncio.Event()

    async def model_call():
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    reply = asyncio.create_task(steer.unless_stopped(RUN, {"m1"}, model_call))
    await asyncio.sleep(0.03)
    assert not reply.done()
    await steer.stop_reply(RUN, "m1")
    with pytest.raises(steer.ReplyStopped):
        await asyncio.wait_for(reply, 2)
    assert cancelled.is_set()


async def test_a_late_stop_leaves_the_next_reply_alone():
    await steer.stop_reply(RUN, "m1")

    async def answer():
        return "done"

    assert await steer.unless_stopped(RUN, {"m2"}, answer) == "done"
    with pytest.raises(steer.ReplyStopped):
        await steer.unless_stopped(RUN, {"m1"}, answer)


async def test_an_error_in_the_work_is_passed_on():
    async def broken():
        raise ValueError("model broke")

    with pytest.raises(ValueError, match="model broke"):
        await steer.unless_stopped(RUN, {"m1"}, broken)


def _planner(monkeypatch):
    r = PlanningRunner(SimpleNamespace(), RUN)
    r.posted, r.saved, r.ran = [], [], []
    r._answering = {"m1"}
    r._state = {"seen": ["m0"]}

    async def yes():
        return True

    async def nothing():
        return None

    async def post(text, card=None):
        r.posted.append((text, card))

    async def save(transcript, seen):
        r.saved.append((transcript, seen))

    async def dispatch(name, args):
        r.ran.append(name)
        return {"ok": True}

    monkeypatch.setattr(r, "_still_planning", yes)
    monkeypatch.setattr(r, "_refresh_files", nothing)
    monkeypatch.setattr(r, "_preamble", lambda: [])
    monkeypatch.setattr(r, "_post", post)
    monkeypatch.setattr(r, "_save", save)
    monkeypatch.setattr(r, "dispatch", dispatch)
    return r


@pytest.mark.parametrize("tool", ["propose_settings", "request_start"])
async def test_a_reply_stopped_during_the_model_call_shows_no_text_and_no_card(monkeypatch, tool):
    r = _planner(monkeypatch)

    async def complete(transcript, tools, **kw):
        await steer.stop_reply(RUN, "m1")
        return {"content": "Here is the plan", "tool_calls": [{"id": "c1", "name": tool, "arguments": "{}"}]}, transcript

    monkeypatch.setattr(r, "_complete_in_context", complete)
    asked = [{"role": "user", "content": "[Operator] plan it"}]
    with pytest.raises(steer.ReplyStopped):
        await r._converse(asked)
    assert r.posted == [] and r.ran == []
    assert await r._end_stopped() is True
    assert r.posted == [("Stopped.", {"type": "stopped"})]
    assert r.saved == [([*asked, {"role": "user", "content": STOPPED_NOTE}], {"m0", "m1"})]


async def test_a_stop_between_two_tools_keeps_the_second_from_running(monkeypatch):
    r = _planner(monkeypatch)

    async def complete(transcript, tools, **kw):
        calls = [{"id": n, "name": n, "arguments": "{}"} for n in ("propose_settings", "request_start")]
        return {"content": "Drafted.", "tool_calls": calls}, transcript

    async def dispatch(name, args):
        r.ran.append(name)
        await steer.stop_reply(RUN, "m1")
        return {"ok": True}

    monkeypatch.setattr(r, "_complete_in_context", complete)
    monkeypatch.setattr(r, "dispatch", dispatch)
    with pytest.raises(steer.ReplyStopped):
        await r._converse([{"role": "user", "content": "[Operator] plan it"}])
    assert r.ran == ["propose_settings"]
    assert r.posted == [("Drafted.", None)]
    assert planning_runner.STOPPED_NOTE not in [m["content"] for m in r._progress]


@pytest.mark.parametrize("ts", ["2027-01-02T10:00:00.000005+00:00", "2027-01-02T10:00:00.000001+00:00",
                                "2027-01-02T10:00:00+00:00"])
def test_a_message_moved_to_the_front_sorts_first(ts):
    assert before(ts) < ts
    assert before(before(ts)) < before(ts)
