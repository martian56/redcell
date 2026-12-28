"""Executor reports and operator messages when finish, Redis or a cancellation gets in the way."""

import json
from contextlib import asynccontextmanager

import pytest
from redcell_core import steer
from redcell_core.engine.runner import LiveRunner


class _Redis:
    def __init__(self):
        self.down, self.lists, self.hashes = False, {}, {}

    def _check(self):
        if self.down:
            raise ConnectionError("redis is down")

    async def rpush(self, key, value):
        self._check()
        self.lists.setdefault(key, []).append(value)

    async def lrange(self, key, start, end):
        self._check()
        return list(self.lists.get(key, []))

    async def lrem(self, key, count, value):
        self._check()
        self.lists[key].remove(value)

    async def hset(self, key, field, value):
        self._check()
        self.hashes.setdefault(key, {})[field] = value

    async def expire(self, key, seconds):
        self._check()

    async def hgetall(self, key):
        self._check()
        return dict(self.hashes.get(key, {}))

    async def hdel(self, key, *fields):
        self._check()
        for field in fields:
            self.hashes.get(key, {}).pop(field, None)


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    client = _Redis()
    monkeypatch.setattr(steer, "_r", client)
    return client


@asynccontextmanager
async def _no_session():
    yield None


async def _nothing(*args, **kwargs):
    return None


def _runner(monkeypatch):
    r = LiveRunner(object(), "run-storage")
    for name in ("_event", "_gate", "_message_operator", "_decision_open", "_decision_close", "_stall_nudge",
                 "_findings_roster"):
        monkeypatch.setattr(r, name, _nothing)

    async def not_stopped():
        return False

    monkeypatch.setattr(r, "_stopped", not_stopped)
    return r


def _finish():
    return {"tool_calls": [{"id": "c1", "name": "finish", "arguments": '{"summary": "done"}'}]}


def _answer_with_finish(monkeypatch, r):
    seen = []

    async def complete(messages, tools, after=None):
        seen.append(messages)
        return _finish(), messages

    monkeypatch.setattr(r, "_complete_in_context", complete)
    return seen


async def test_finish_waits_until_a_late_report_was_read(monkeypatch):
    r = _runner(monkeypatch)
    seen = _answer_with_finish(monkeypatch, r)
    await r._keep_report("web", {"summary": "the login is weak"})
    out = await r._act({"messages": [], "pending": _finish()})
    assert not out["done"] and "finish_deferred" in out["messages"][-1]["content"]
    assert out["used_reports"] == [] and len(r._executor_reports) == 1

    out = await r._act(await r._plan(out))
    assert "the login is weak" in json.dumps(seen[0])
    assert out["done"] is True and await steer.kept_reports(r.run_id) == []


async def test_a_resumed_finish_waits_until_the_lost_executors_were_named(monkeypatch):
    r = _runner(monkeypatch)
    seen = _answer_with_finish(monkeypatch, r)
    r._lost_executors = [{"id": "lost-1", "agent": "scanner", "objective": "map the ports", "lost": True}]
    out = await r._act({"messages": [], "pending": _finish()})
    assert not out["done"]
    out = await r._act(await r._plan(out))
    assert "scanner: map the ports" in json.dumps(seen[0]) and out["done"] is True
