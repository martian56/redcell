"""Which running runs still have a worker behind them, told through Redis."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Iterable
from uuid import uuid4

import redis.asyncio as redis
from arq.constants import default_queue_name, in_progress_key_prefix
from arq.jobs import Job

from .config import settings
from .logs import get_logger

BEAT_EVERY = 20
BEAT_EXPIRES = 120
SUSPECT_EXPIRES = 300
CHECK_EVERY = 60
_CHECK_KEY = "run-lost-check"
_RECOVERY_JOB = "resume-running:"

_r = redis.from_url(settings.redis_url)
_here: set[str] = set()


def _beat_key(run_id: str) -> str:
    return f"run-beat:{run_id}"


def _suspect_key(run_id: str) -> str:
    return f"run-suspect:{run_id}"


async def _beat(run_id: str) -> None:
    try:
        await _r.set(_beat_key(run_id), "1", ex=BEAT_EXPIRES)
    except Exception as exc:
        get_logger("liveness").warning("could not record that run %s is alive: %s", run_id, exc)


async def _keep_beating(run_id: str) -> None:
    while True:
        await asyncio.sleep(BEAT_EVERY)
        await _beat(run_id)


@contextlib.asynccontextmanager
async def beating(run_id: str) -> AsyncIterator[None]:
    """Mark the run as alive for as long as the block runs. The first mark is there before the block starts."""
    _here.add(run_id)
    task = None
    try:
        await _beat(run_id)
        task = asyncio.create_task(_keep_beating(run_id))
        yield
    finally:
        _here.discard(run_id)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


async def alive(r, run_id: str) -> bool:
    return run_id in _here or bool(await r.exists(_beat_key(run_id)))


async def my_turn_to_check(r) -> bool:
    """One worker does each check, so the two checks a lost run needs are really a minute apart."""
    return bool(await r.set(_CHECK_KEY, "1", nx=True, ex=CHECK_EVERY - 5))


async def queue_recovery(r) -> None:
    """Ask for the running runs to be picked up again. No run counts as lost while this job is in the queue."""
    await r.enqueue_job("resume_running", _job_id=f"{_RECOVERY_JOB}{uuid4().hex}")


async def _queued_jobs(r) -> list[str]:
    return [raw.decode() if isinstance(raw, bytes) else raw for raw in await r.zrange(default_queue_name, 0, -1)]


async def _waiting_for_a_worker(r, job_ids: Iterable[str]) -> set[str]:
    waiting: set[str] = set()
    for job_id in job_ids:
        if await r.exists(in_progress_key_prefix + job_id):
            continue
        job = await Job(job_id, r).info()
        if job is not None and job.function == "run_engagement" and job.args:
            waiting.add(job.args[0])
    return waiting


async def lost(r, run_ids: Iterable[str]) -> list[str]:
    """The runs that had no worker and no waiting job on two checks in a row."""
    silent = []
    for run_id in run_ids:
        if await alive(r, run_id):
            await r.delete(_suspect_key(run_id))
        else:
            silent.append(run_id)
    if not silent:
        return []
    job_ids = await _queued_jobs(r)
    if any(job_id.startswith(_RECOVERY_JOB) for job_id in job_ids):
        return []
    waiting = await _waiting_for_a_worker(r, job_ids)
    found = []
    for run_id in silent:
        if run_id in waiting:
            await r.delete(_suspect_key(run_id))
        elif not await r.set(_suspect_key(run_id), "1", nx=True, ex=SUSPECT_EXPIRES):
            await r.delete(_suspect_key(run_id))
            found.append(run_id)
    return found
