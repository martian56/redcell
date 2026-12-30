from __future__ import annotations

import asyncio

import pytest
from redcell_core import steer
from redcell_core.engine.planning import runner as planning_runner
from redcell_core.engine.planning.runner import run_planning_turn

RUN = "run-1"
LOCK = f"planning-lock:{RUN}"


class _Redis:
    def __init__(self):
        self.values = {}
        self.pending = set()
        self.down = False

    def _answer(self):
        if self.down:
            raise ConnectionError("redis is down")

    async def set(self, key, value, ex=None, xx=False):
        self._answer()
        if xx and key not in self.values:
            return None
        self.values[key] = value
        return True

    async def get(self, key):
        self._answer()
        return self.values.get(key)

    async def delete(self, key):
        self._answer()
        self.values.pop(key, None)

    async def smembers(self, key):
        self._answer()
        return set(self.pending)

    async def eval(self, script, keys, *args):
        self._answer()
        lock, token = args[0], args[keys]
        holder = self.values.get(lock)
        if script == steer._TAKE_PLANNING:
            if holder not in (None, token):
                return 0
            self.values[lock] = token
            self.pending.add(args[-1])
            return 1
        if script == steer._RELEASE_PLANNING:
            if holder != token:
                return 0
            del self.values[lock]
            self.pending.discard(args[-1])
            return 1
        assert script == steer._EXPIRE_IF_SAME
        return int(holder == token)


@pytest.fixture
def fake(monkeypatch):
    client = _Redis()
    monkeypatch.setattr(steer, "_r", client)
    monkeypatch.setattr(steer, "REDIS_RETRY", 0.01)
    monkeypatch.setattr(steer, "PLANNING_LOCK_RENEW", 0.02)
    monkeypatch.setattr(steer, "PLANNING_LOCK_TTL", 0.3)
    monkeypatch.setattr(steer, "PLANNING_LOCK_MARGIN", 0.1)
    return client


def _turns(monkeypatch, turn):
    calls = []

    async def fake_turn(self):
        calls.append(self.run_id)
        await turn(len(calls))

    monkeypatch.setattr(planning_runner.PlanningRunner, "turn", fake_turn)
    return calls


async def test_a_turn_stops_when_someone_else_has_its_lock(fake, monkeypatch):
    finished = []

    async def turn(number):
        fake.values[LOCK] = "another-turn"
        await asyncio.sleep(2)
        finished.append(number)

    calls = _turns(monkeypatch, turn)
    assert await run_planning_turn(None, RUN) is False
    assert calls == [RUN] and finished == []
    assert fake.values[LOCK] == "another-turn"
    assert await steer.planning_dirty(RUN)


async def test_a_turn_stops_before_its_lock_expires_and_runs_again_once_redis_is_back(fake, monkeypatch):
    finished = []

    async def turn(number):
        if number == 1:
            fake.down = True
            asyncio.get_running_loop().call_later(0.5, setattr, fake, "down", False)
            await asyncio.sleep(5)
        finished.append(number)

    calls = _turns(monkeypatch, turn)

    async def lock_expires():
        await asyncio.sleep(0.4)
        fake.values.pop(LOCK, None)

    expiry = asyncio.create_task(lock_expires())
    assert await asyncio.wait_for(run_planning_turn(None, RUN), 4) is True
    await expiry
    assert calls == [RUN, RUN] and finished == [2]


async def test_renewals_keep_a_turn_running_past_the_lifetime_of_the_lock(fake, monkeypatch):
    async def turn(number):
        await asyncio.sleep(0.8)

    calls = _turns(monkeypatch, turn)
    assert await run_planning_turn(None, RUN) is True
    assert calls == [RUN] and LOCK not in fake.values


async def test_a_timeout_inside_the_turn_is_not_a_lost_lock(fake):
    with pytest.raises(TimeoutError):
        async with steer.keeping_planning(RUN, "token"):
            raise TimeoutError


async def test_nobody_gets_the_lock_while_redis_is_down(fake):
    fake.down = True
    waiting = asyncio.create_task(steer.acquire_planning(RUN))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    fake.values[LOCK] = "another-turn"
    fake.down = False
    assert await asyncio.wait_for(waiting, 2) is None


async def test_a_held_lock_asks_the_caller_to_come_back(fake, monkeypatch):
    async def turn(number):
        pass

    calls = _turns(monkeypatch, turn)
    fake.values[LOCK] = "dead-worker"
    assert await run_planning_turn(None, RUN) is False
    assert await run_planning_turn(None, RUN, again=True) is False
    del fake.values[LOCK]
    assert await run_planning_turn(None, RUN, again=True) is True
    assert calls == [RUN]
    assert await run_planning_turn(None, RUN, again=True) is True
    assert calls == [RUN]


async def test_a_run_stays_pending_until_its_turn_is_done(fake, monkeypatch):
    async def turn(number):
        assert await steer.pending_planning() == [RUN]

    _turns(monkeypatch, turn)
    await run_planning_turn(None, RUN)
    assert await steer.pending_planning() == []
