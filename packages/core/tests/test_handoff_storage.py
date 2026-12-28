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


async def test_ids_redis_did_not_take_off_are_kept_and_tried_again(monkeypatch, fake_redis):
    r = _runner(monkeypatch)
    seen = _answer_with_finish(monkeypatch, r)
    await steer.push_steer(r.run_id, "look at the upload form")
    await r._keep_report("web", {"summary": "the login is weak"})
    planned = await r._plan({"messages": [], "steps": 0})
    messages, reports = planned["used_messages"], planned["used_reports"]
    assert len(messages) == len(reports) == 1

    fake_redis.down = True
    acted = await r._act({**planned, "pending": {"tool_calls": []}})
    assert (acted["used_messages"], acted["used_reports"]) == (messages, reports)
    again = await r._plan(acted)
    assert (again["used_messages"], again["used_reports"]) == (messages, reports)
    assert json.dumps(seen[1]).count("look at the upload form") == 1

    fake_redis.down = False
    settled = await r._settle(again)
    assert (settled["used_messages"], settled["used_reports"]) == ([], [])
    assert await steer.read_steer(r.run_id) == [] and await steer.kept_reports(r.run_id) == []


async def test_a_restart_does_not_deliver_a_saved_report_again(monkeypatch, fake_redis):
    from redcell_core.engine.run import handoff

    async def no_rows(s, run_id):
        return []

    async def refused(*args):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(handoff, "session_scope", _no_session)
    monkeypatch.setattr(handoff.agents_repo, "unreported", no_rows)
    await steer.push_steer("run-storage", "look at the upload form")
    message = (await steer.read_steer("run-storage"))[0]["id"]
    for name in ("used", "unread"):
        await steer.keep_report("run-storage", {"id": name, "agent": name, "report": {"summary": name}})
    monkeypatch.setattr(fake_redis, "hdel", refused)
    monkeypatch.setattr(fake_redis, "lrem", refused)

    r = _runner(monkeypatch)
    await r._restore_handoffs({"used_messages": [message], "used_reports": ["used"]})
    assert [e["id"] for e in r._executor_reports] == ["unread"]
    assert await r._waiting_messages() == []


def _executor_rows(monkeypatch, r, report):
    from types import SimpleNamespace

    from redcell_core.engine.run import executor

    updates = []

    async def add(s, data):
        return SimpleNamespace(id="ag-1")

    async def update(s, aid, **fields):
        kept = [e["id"] for e in r._executor_reports]
        updates.append({"id": aid, "kept": kept, **fields})

    async def steps(*args):
        return report

    monkeypatch.setattr(executor, "session_scope", _no_session)
    monkeypatch.setattr(executor.agents_repo, "add", add)
    monkeypatch.setattr(executor.agents_repo, "add_edge", _nothing)
    monkeypatch.setattr(executor.agents_repo, "update", update)
    monkeypatch.setattr(executor.shells_repo, "create", add)
    monkeypatch.setattr(executor.shells_repo, "set_status", _nothing)
    monkeypatch.setattr(executor, "persist_shell_output", _nothing)
    monkeypatch.setattr(r, "_delegate_steps", steps)
    return updates


async def test_a_report_is_stored_before_its_executor_is_done(monkeypatch):
    r = _runner(monkeypatch)
    updates = _executor_rows(monkeypatch, r, {"summary": "the login is weak"})
    await r._run_executor("web", "test the login", 5, [])
    assert [(u["status"], u["outcome"], u["kept"]) for u in updates] == [("done", "the login is weak", ["ag-1"])]
    assert [e["id"] for e in await steer.kept_reports(r.run_id)] == ["ag-1"]


async def test_an_executor_whose_report_was_not_stored_stays_open(monkeypatch, fake_redis):
    r = _runner(monkeypatch)
    updates = _executor_rows(monkeypatch, r, {"summary": "the login is weak"})
    fake_redis.down = True
    await r._run_executor("web", "test the login", 5, [])
    assert [(u["status"], u["outcome"], u["finished_at"]) for u in updates] == [("running", None, None)]
    assert [e["report"]["summary"] for e in r._executor_reports] == ["the login is weak"]


async def test_an_executor_cancelled_while_its_report_is_stored_can_be_recovered(monkeypatch, fake_redis):
    import asyncio

    from redcell_core.repositories import agents as agents_repo

    r = _runner(monkeypatch)
    updates = _executor_rows(monkeypatch, r, {"summary": "the login is weak"})
    writing = asyncio.Event()

    async def slow(*args):
        writing.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(fake_redis, "hset", slow)
    task = asyncio.create_task(r._run_executor("web", "test the login", 5, []))
    await asyncio.wait_for(writing.wait(), 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [(u["status"], u["outcome"]) for u in updates] == [("idle", agents_repo.STOPPED_EARLY)]


async def test_a_lost_executor_that_was_not_stored_stays_recoverable(monkeypatch, fake_redis):
    from types import SimpleNamespace

    from redcell_core.engine.run import handoff

    row = SimpleNamespace(id="ag-1", name="scanner", objective="map the ports", action="", status="running",
                          finished_at=None, outcome=None)

    async def rows(s, run_id):
        return [row]

    class _Session:
        flush = _nothing

    @asynccontextmanager
    async def session():
        yield _Session()

    monkeypatch.setattr(handoff, "session_scope", session)
    monkeypatch.setattr(handoff.agents_repo, "unreported", rows)
    r = _runner(monkeypatch)
    fake_redis.down = True
    await r._restore_handoffs(None)
    assert (row.status, row.outcome) == ("idle", handoff.agents_repo.STOPPED_EARLY)

    fake_redis.down = False
    await r._restore_handoffs(None)
    assert (row.status, row.outcome) == ("idle", handoff.agents_repo.LOST)
    assert [e["agent"] for e in r._lost_executors] == ["scanner"]
