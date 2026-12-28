"""Which runs count as lost, checked without a Redis server."""

import asyncio
from types import SimpleNamespace

import pytest
from redcell_core import liveness


class FakeRedis:
    def __init__(self):
        self.keys = {}
        self.queue = {}

    async def exists(self, key):
        return int(key in self.keys)

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.keys:
            return None
        self.keys[key] = value
        return True

    async def delete(self, *keys):
        for key in keys:
            self.keys.pop(key, None)

    async def zrange(self, name, start, end):
        return [job_id.encode() for job_id in self.queue]

    async def enqueue_job(self, function, *args, _job_id=None):
        job_id = _job_id or f"job-{len(self.queue)}"
        self.queue[job_id] = SimpleNamespace(function=function, args=args)
        return job_id


@pytest.fixture
def r(monkeypatch):
    fake = FakeRedis()

    class FakeJob:
        def __init__(self, job_id, r):
            self.job_id = job_id

        async def info(self):
            return fake.queue.get(self.job_id)

    monkeypatch.setattr(liveness, "Job", FakeJob)
    return fake


async def test_no_run_is_lost_until_startup_recovery_has_run(r):
    assert await liveness.lost(r, ["run-1"]) == []
    await liveness.queue_recovery(r)
    [recovery] = r.queue
    for _ in range(3):
        assert await liveness.lost(r, ["run-1"]) == []
    r.keys[f"arq:in-progress:{recovery}"] = "1"
    for _ in range(3):
        assert await liveness.lost(r, ["run-1"]) == []
    resumed = await r.enqueue_job("run_engagement", "run-1")
    del r.queue[recovery]
    for _ in range(3):
        assert await liveness.lost(r, ["run-1"]) == []
    del r.queue[resumed]
    assert await liveness.lost(r, ["run-1"]) == []
    assert await liveness.lost(r, ["run-1"]) == ["run-1"]


async def test_the_recovery_of_every_restarted_worker_is_waited_for(r):
    await liveness.queue_recovery(r)
    await liveness.queue_recovery(r)
    first, second = r.queue
    del r.queue[first]
    for _ in range(3):
        assert await liveness.lost(r, ["run-1"]) == []
    del r.queue[second]
    assert await liveness.lost(r, ["run-1"]) == []
    assert await liveness.lost(r, ["run-1"]) == ["run-1"]


async def test_a_run_cancelled_during_its_first_beat_is_not_left_alive(r, monkeypatch):
    pending = asyncio.Event()

    async def beat(run_id):
        pending.set()
        await asyncio.Event().wait()

    async def enter():
        async with liveness.beating("run-1"):
            pytest.fail("the block must not start")

    monkeypatch.setattr(liveness, "_beat", beat)
    task = asyncio.create_task(enter())
    await asyncio.wait_for(pending.wait(), timeout=5)
    assert await liveness.alive(r, "run-1")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not await liveness.alive(r, "run-1")
