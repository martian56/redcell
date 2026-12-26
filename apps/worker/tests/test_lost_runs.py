"""Runs with no worker behind them are marked as failed."""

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
from worker.settings import WorkerSettings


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
        for _ in range(3):
            await tasks.fail_lost_runs({"redis": pool})
    assert await _status(rid) == "running"
    await pool.set(f"run-beat:{rid}", "1", ex=30)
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


def test_the_check_is_scheduled():
    assert tasks.fail_lost_runs in [job.coroutine for job in WorkerSettings.cron_jobs]
