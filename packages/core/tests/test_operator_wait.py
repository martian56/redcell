"""A run blocked on an operator question is marked as waiting until it is answered or stopped."""

import asyncio
import json

import pytest
import redis.asyncio as redis
from redcell_core import steer
from redcell_core.bus import chat_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.models import Notification
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.signing import signed
from sqlalchemy import select


@pytest.fixture(autouse=True)
async def _fresh_redis(monkeypatch):
    client = redis.from_url(settings.redis_url, decode_responses=True)
    monkeypatch.setattr(steer, "_r", client)
    yield
    await client.aclose()


class _GateBus:
    def __init__(self):
        self.published: list[tuple[str, dict]] = []
        self.answer: asyncio.Queue[dict] = asyncio.Queue()

    async def publish_json(self, channel, payload):
        self.published.append((channel, payload))

    async def subscribe(self, channel):
        while True:
            yield json.dumps(await self.answer.get())


async def _runner(bus) -> LiveRunner:
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Waiting run", "client": "C", "kind": "general",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Exploitation", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
    r = LiveRunner(bus, run.id)
    r.session_id = ses.id
    r._stop_requested = False
    return r


async def _questions_for(run_id: str) -> list[Notification]:
    async with session_scope() as s:
        rows = await s.execute(select(Notification).where(Notification.kind == "operator_question"))
        return [n for n in rows.scalars().all() if n.link and f"run={run_id}" in n.link]


async def _set_question_notifications(on: bool) -> None:
    async with session_scope() as s:
        cfg = await settings_repo.get(s)
        cfg.notifications = {**(cfg.notifications or {}), "operator_questions": on}


async def _until(check, timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not await check():
        assert loop.time() < end, "condition never held"
        await asyncio.sleep(0.02)


async def test_question_marks_the_run_waiting_until_answered():
    await _set_question_notifications(True)
    bus = _GateBus()
    r = await _runner(bus)
    ask = asyncio.create_task(r._ask_operator("Raise to full?", ["Allow", "Keep the current mode"]))

    async def waiting():
        return await steer.get_awaiting(r.run_id) is not None

    await _until(waiting)
    wait = await steer.get_awaiting(r.run_id)
    question = next(p for _, p in bus.published if p.get("options"))
    assert wait["messageId"] == question["id"]
    assert wait["askedAt"] == question["ts"]
    assert wait["question"] == "Raise to full?"

    await bus.answer.put({"role": "operator", "text": "Allow"})
    await asyncio.sleep(0.1)
    assert not ask.done()
    await bus.answer.put(signed(chat_channel(r.run_id), {"role": "operator", "text": "Allow"}))
    assert await asyncio.wait_for(ask, 3) == "Allow"
    assert await steer.get_awaiting(r.run_id) is None

    notes = await _questions_for(r.run_id)
    assert len(notes) == 1
    assert notes[0].title == "A run is waiting for your answer"
    assert notes[0].body.startswith("Waiting run: Raise to full?")
    assert f"ask={question['id']}" in notes[0].link


async def test_stopping_the_run_ends_the_wait_and_clears_it():
    bus = _GateBus()
    r = await _runner(bus)
    ask = asyncio.create_task(r._ask_operator("Which host first?", None))

    async def waiting():
        return await steer.is_awaiting(r.run_id)

    await _until(waiting)
    r._stop_requested = True
    assert await asyncio.wait_for(ask, 3) is None
    assert await steer.get_awaiting(r.run_id) is None


async def test_question_notification_respects_the_setting():
    await _set_question_notifications(False)
    try:
        bus = _GateBus()
        r = await _runner(bus)
        ask = asyncio.create_task(r._ask_operator("Keep going?", ["Yes", "No"]))

        async def waiting():
            return await steer.is_awaiting(r.run_id)

        await _until(waiting)
        await bus.answer.put(signed(chat_channel(r.run_id), {"role": "operator", "text": "Yes"}))
        await asyncio.wait_for(ask, 3)
        assert await _questions_for(r.run_id) == []
    finally:
        await _set_question_notifications(True)


async def test_awaiting_many_reads_only_waiting_runs():
    await steer.set_awaiting("run-wait-a", True, message_id="msg-a", asked_at="2026-12-01T00:00:00Z",
                             question="q")
    await steer.set_awaiting("run-wait-b", False)
    try:
        got = await steer.awaiting_many(["run-wait-a", "run-wait-b"])
        assert list(got) == ["run-wait-a"]
        assert got["run-wait-a"]["messageId"] == "msg-a"
    finally:
        await steer.set_awaiting("run-wait-a", False)


async def test_an_answer_sent_while_the_question_is_announced_is_not_lost():
    from redcell_core.bus import Bus, _MemoryBackend

    bus = Bus("redis://unused")
    bus._memory = _MemoryBackend()
    r = await _runner(bus)

    async def answer_during_notify(question, message_id):
        channel = chat_channel(r.run_id)
        await bus.publish_json(channel, signed(channel, {"role": "operator", "text": "Allow"}))

    r._notify_question = answer_during_notify
    reply = await asyncio.wait_for(r._ask_operator("Raise to full?", ["Allow", "Keep the current mode"]), 3)
    assert reply == "Allow"
    assert await steer.get_awaiting(r.run_id) is None
