"""The chat of a run that is not live answers one message at a time."""

from __future__ import annotations

import asyncio

import pytest
from redcell_core import steer

RUN = "run-1"


class _Redis:
    def __init__(self):
        self.values = {}
        self.renewed = 0
        self.down = False

    def _check(self):
        if self.down:
            raise ConnectionError("redis is down")

    async def set(self, key, value, nx=False, ex=None):
        self._check()
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def exists(self, key):
        self._check()
        return int(key in self.values)

    async def eval(self, script, keys, *args):
        self._check()
        key, token = args[0], args[1]
        if script == steer._HOLD_UNLESS_TAKEN and key not in self.values:
            self.values[key] = token
        if self.values.get(key) != token:
            return 0
        if script == steer._CLEAR_IF_SAME:
            del self.values[key]
        else:
            assert script == steer._HOLD_UNLESS_TAKEN
            self.renewed += 1
        return 1


@pytest.fixture
def fake(monkeypatch):
    client = _Redis()
    monkeypatch.setattr(steer, "_r", client)
    monkeypatch.setattr(steer, "ANSWER_LOCK_RENEW", 0.01)
    return client


async def test_only_one_message_is_answered_at_a_time(fake):
    turn = await steer.begin_answering(RUN)
    assert turn and await steer.answering(RUN)
    assert await steer.begin_answering(RUN) is None
    assert await steer.begin_answering("run-2")
    async with steer.keeping_answering(RUN, turn):
        await asyncio.sleep(0.05)
        assert await steer.begin_answering(RUN) is None
    assert fake.renewed
    assert not await steer.answering(RUN)
    assert await steer.begin_answering(RUN)


async def test_the_chat_is_let_go_when_the_answer_fails(fake):
    turn = await steer.begin_answering(RUN)
    with pytest.raises(RuntimeError):
        async with steer.keeping_answering(RUN, turn):
            raise RuntimeError("model broke")
    assert not await steer.answering(RUN)


async def test_an_old_turn_does_not_release_a_newer_one(fake):
    await steer.begin_answering(RUN)
    await steer.end_answering(RUN, "someone else")
    assert await steer.answering(RUN)


async def test_an_answer_stops_before_the_chat_could_go_to_another(fake, monkeypatch):
    monkeypatch.setattr(steer, "ANSWER_LOCK_TTL", 0.3)
    monkeypatch.setattr(steer, "ANSWER_LOCK_MARGIN", 0.1)
    monkeypatch.setattr(steer, "REDIS_RETRY", 0.01)
    turn = await steer.begin_answering(RUN)
    fake.down = True
    with pytest.raises(steer.AnsweringLost):
        async with asyncio.timeout(3), steer.keeping_answering(RUN, turn):
            await asyncio.Event().wait()


async def test_an_answer_stops_once_another_has_the_chat(fake):
    turn = await steer.begin_answering(RUN)
    fake.values[f"answering:{RUN}"] = "someone else"
    with pytest.raises(steer.AnsweringLost):
        async with asyncio.timeout(3), steer.keeping_answering(RUN, turn):
            await asyncio.Event().wait()
    assert fake.values[f"answering:{RUN}"] == "someone else"


async def test_an_answer_begun_without_redis_takes_the_chat_once_redis_is_back(fake, monkeypatch):
    monkeypatch.setattr(steer, "REDIS_RETRY", 0.01)
    fake.down = True
    turn = await steer.begin_answering(RUN)
    async with steer.keeping_answering(RUN, turn):
        fake.down = False
        await asyncio.sleep(0.1)
        assert await steer.begin_answering(RUN) is None


async def test_messages_are_still_answered_without_redis(fake):
    fake.down = True
    assert await steer.begin_answering(RUN)
    assert await steer.answering(RUN) is False


async def test_queued_messages_wait_until_redis_says_whose_turn_it_is(fake, monkeypatch):
    monkeypatch.setattr(steer, "REDIS_RETRY", 0.01)
    fake.down = True
    workers = [asyncio.create_task(steer.wait_to_answer(RUN)) for _ in range(3)]
    await asyncio.sleep(0.05)
    assert not any(w.done() for w in workers)
    fake.down = False
    turns = await asyncio.wait_for(asyncio.gather(*workers), 3)
    assert len([t for t in turns if t]) == 1


async def test_only_one_of_two_messages_answers_an_open_question(fake):
    await steer.set_awaiting(RUN, True, question="Which host?")
    token = fake.values[f"awaiting:{RUN}"]
    assert await steer.clear_awaiting_if(RUN, token) is True
    assert await steer.clear_awaiting_if(RUN, token) is False
