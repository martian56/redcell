"""Runs with no worker behind them are marked as failed."""

import asyncio

import pytest
import redis.asyncio as redis
from arq import create_pool
from redcell_core import liveness
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.queue import redis_settings
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from worker import tasks


@pytest.fixture
async def pool(monkeypatch):
    client = redis.from_url(settings.redis_url)
    monkeypatch.setattr(liveness, "_r", client)
    pool = await create_pool(redis_settings())
    yield pool
    await pool.aclose()
    await client.aclose()


async def _run(status="running", kind=None):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "L", "client": "C", "scope": [], "targets": []})
        data = {"session_id": ses.id, "name": "r", "status": status, "phase": "Recon", "model": "vendor/text-model"}
        run = await runs_repo.create(s, {**data, **({"kind": kind} if kind else {})})
        return run.id


@pytest.fixture
def posted(monkeypatch):
    out = []

    async def publish_json(channel, payload):
        out.append((channel, payload["text"]))

    monkeypatch.setattr(tasks.bus, "publish_json", publish_json)
    return out


@pytest.fixture
def only(monkeypatch, posted):
    chosen = []

    async def list_by_status(s, status):
        rows = [await runs_repo.get(s, rid) for rid in chosen]
        return [r for r in rows if r.status == status]

    monkeypatch.setattr(tasks.runs_repo, "list_by_status", list_by_status)
    return chosen


async def _status(rid):
    async with session_scope() as s:
        return (await runs_repo.get(s, rid)).status


async def test_a_run_without_a_worker_fails_on_the_second_check(pool, only, posted):
    rid = await _run()
    only.append(rid)
    await tasks.fail_lost_runs({"redis": pool})
    assert await _status(rid) == "running"
    await tasks.fail_lost_runs({"redis": pool})
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        [msg] = await chat_repo.list_for_run(s, rid)
    assert run.status == "failed" and run.failure_reason == tasks.LOST_RUN
    assert msg.text == f"{tasks.LOST_RUN} Press Resume to continue it."
    assert posted == [(f"chat:{rid}", msg.text)]


async def test_a_run_with_a_worker_is_left_alone(pool, only, monkeypatch):
    rid = await _run()
    only.append(rid)
    async with liveness.beating(rid):
        assert 0 < await pool.ttl(f"run-beat:{rid}") <= liveness.BEAT_EXPIRES
        for _ in range(3):
            await tasks.fail_lost_runs({"redis": pool})
    assert rid not in liveness._here
    for _ in range(3):
        await tasks.fail_lost_runs({"redis": pool})
    assert await _status(rid) == "running"
    await pool.delete(f"run-beat:{rid}")


async def test_a_run_waiting_for_a_free_worker_is_left_alone(pool, only):
    rid = await _run()
    only.append(rid)
    job = await pool.enqueue_job("run_engagement", rid)
    try:
        for _ in range(3):
            await tasks.fail_lost_runs({"redis": pool})
        assert await _status(rid) == "running"
        await pool.set(f"arq:in-progress:{job.job_id}", "1", ex=30)
        for _ in range(2):
            await tasks.fail_lost_runs({"redis": pool})
        assert await _status(rid) == "failed"
    finally:
        await pool.zrem("arq:queue", job.job_id)
        await pool.delete(f"arq:job:{job.job_id}", f"arq:in-progress:{job.job_id}")


async def test_a_run_is_not_lost_before_startup_recovery_has_run(pool, only):
    rid = await _run()
    only.append(rid)
    before = set(await pool.zrange("arq:queue", 0, -1))
    try:
        await tasks.fail_lost_runs({"redis": pool})
        await liveness.queue_recovery(pool)
        [recovery] = set(await pool.zrange("arq:queue", 0, -1)) - before
        for _ in range(3):
            await tasks.fail_lost_runs({"redis": pool})
        assert await _status(rid) == "running"
        await tasks.resume_running({"redis": pool})
        await pool.zrem("arq:queue", recovery)
        for _ in range(3):
            await tasks.fail_lost_runs({"redis": pool})
        assert await _status(rid) == "running"
        [resumed] = set(await pool.zrange("arq:queue", 0, -1)) - before
        await pool.zrem("arq:queue", resumed)
        for _ in range(2):
            await tasks.fail_lost_runs({"redis": pool})
        assert await _status(rid) == "failed"
    finally:
        for job_id in set(await pool.zrange("arq:queue", 0, -1)) - before:
            await pool.zrem("arq:queue", job_id)
        async for key in pool.scan_iter("arq:job:resume-running:*"):
            await pool.delete(key)


async def test_one_good_sign_clears_the_suspicion(pool, only):
    rid = await _run()
    only.append(rid)
    await tasks.fail_lost_runs({"redis": pool})
    async with liveness.beating(rid):
        await tasks.fail_lost_runs({"redis": pool})
    await pool.delete(f"run-beat:{rid}")
    await tasks.fail_lost_runs({"redis": pool})
    assert await _status(rid) == "running"


async def test_a_run_is_alive_while_its_job_works(pool, monkeypatch):
    seen = []

    async def run_one(self, run_id):
        seen.append(run_id in liveness._here)

    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(tasks.Simulator, "run_one", run_one)
    rid = await _run("queued")
    await tasks.run_engagement({}, rid)
    assert seen == [True] and rid not in liveness._here


async def test_the_mark_is_renewed(pool, monkeypatch):
    monkeypatch.setattr(liveness, "BEAT_EVERY", 0.05)
    rid = await _run()
    async with liveness.beating(rid):
        await pool.delete(f"run-beat:{rid}")
        for _ in range(40):
            if await pool.exists(f"run-beat:{rid}"):
                break
            await asyncio.sleep(0.05)
        assert await pool.exists(f"run-beat:{rid}")


async def test_a_worker_that_takes_the_run_during_the_check_keeps_it(pool, posted):
    rid = await _run()
    async with liveness.beating(rid):
        await tasks._fail_lost_run(pool, rid)
    assert await _status(rid) == "running" and posted == []


async def test_one_worker_does_each_check(pool):
    await pool.delete(liveness._CHECK_KEY)
    assert await liveness.my_turn_to_check(pool)
    assert not await liveness.my_turn_to_check(pool)
    await pool.delete(liveness._CHECK_KEY)


async def test_the_check_keeps_going_without_taking_a_job_slot(pool, monkeypatch):
    checks = []

    async def check(ctx):
        checks.append(1)
        raise RuntimeError("redis is away")

    async def always(r):
        return True

    monkeypatch.setattr(liveness, "CHECK_EVERY", 0.01)
    monkeypatch.setattr(liveness, "my_turn_to_check", always)
    monkeypatch.setattr(tasks, "fail_lost_runs", check)
    task = asyncio.create_task(tasks.watch_for_lost_runs({"redis": pool}))
    await asyncio.sleep(0.3)
    task.cancel()
    assert len(checks) > 1
