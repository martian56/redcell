"""What a worker starts when it comes up."""

import asyncio
import contextlib

import pytest
import redis.asyncio as redis
from redcell_core import steer
from redcell_core.config import settings
from redcell_core.engine import live
from worker import settings as worker_settings
from worker import tasks


@pytest.fixture(autouse=True)
async def _fresh_redis(monkeypatch):
    client = redis.from_url(settings.redis_url, decode_responses=True)
    monkeypatch.setattr(steer, "_r", client)
    yield
    await client.aclose()


@pytest.fixture
def steps(monkeypatch):
    done = []

    def stub(name):
        async def step(*args, **kwargs):
            done.append(name)
        return step

    async def flush_forever(bus):
        await asyncio.Event().wait()

    monkeypatch.setattr(worker_settings, "configure_logging", lambda: None)
    monkeypatch.setattr(worker_settings.bus, "connect", stub("connect"))
    monkeypatch.setattr(worker_settings.bus, "mark_buffered_shells_dirty", stub("mark_buffered_shells_dirty"))
    monkeypatch.setattr(worker_settings.storage, "ensure_buckets", stub("ensure_buckets"))
    monkeypatch.setattr(live, "reconcile_live_connections", stub("reconcile_live_connections"))
    monkeypatch.setattr(worker_settings.shell_output, "flush_forever", flush_forever)
    return done


class Queue:
    def __init__(self):
        self.jobs = []
        self.args = []

    async def enqueue_job(self, function, *args, **kwargs):
        self.jobs.append((function, kwargs))
        self.args.append(args)


@contextlib.asynccontextmanager
async def _started():
    ctx = {"redis": Queue()}
    try:
        await worker_settings.on_startup(ctx)
        yield ctx
    finally:
        for name in ("lost_runs", "shell_flush"):
            task = ctx.get(name)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task


async def test_a_worker_watches_for_lost_runs_from_the_start(steps):
    async with _started() as ctx:
        watcher = ctx["lost_runs"]
        assert isinstance(watcher, asyncio.Task) and not watcher.done()
        assert watcher.get_coro().cr_code is tasks.watch_for_lost_runs.__code__
        assert [function for function, _ in ctx["redis"].jobs] == ["resume_running"]
    assert watcher.cancelled()
    assert steps == ["connect", "ensure_buckets", "reconcile_live_connections", "mark_buffered_shells_dirty"]


async def test_a_worker_clears_planning_locks_and_asks_for_those_turns_again(steps):
    await steer._r.set("planning-lock:run-dead-worker", "owner", ex=900)
    async with _started() as ctx:
        assert ("plan_turn", ("run-dead-worker",)) in [
            (function, args) for (function, _), args in zip(ctx["redis"].jobs, ctx["redis"].args, strict=True)]
        assert not await steer._r.exists("planning-lock:run-dead-worker")
