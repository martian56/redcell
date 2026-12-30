"""Which running runs still have a worker behind them, told through Redis."""

from __future__ import annotations

import asyncio
import contextlib
import weakref
from collections.abc import AsyncIterator, Iterable
from uuid import uuid4

import redis.asyncio as redis
from arq.constants import default_queue_name, in_progress_key_prefix
from arq.jobs import Job

from .config import settings
from .logs import get_logger
from .steer import until_redis_answers

BEAT_EVERY = 20
BEAT_EXPIRES = 120
SUSPECT_EXPIRES = 300
CHECK_EVERY = 60
LEASE_TTL = 60
LEASE_RENEW = 20
LEASE_MARGIN = 10
TAKEOVER_AFTER = LEASE_TTL + 5
RESTART_EXPIRES = 3600
REDIS_ANSWER = 5
REDIS_RETRY = 2
_CHECK_KEY = "run-lost-check"
_RECOVERY_JOB = "resume-running:"
_HOLD_OWNER = """
local holder = redis.call('get', KEYS[1])
if holder and holder ~= ARGV[1] then return 0 end
redis.call('set', KEYS[1], ARGV[1], 'ex', ARGV[2])
return 1
"""
_RELEASE_OWNER = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"
_MARK_RESTART = "local cur = redis.call('get', KEYS[1]); if cur then redis.call('set', KEYS[2], cur, 'ex', ARGV[1]); return 1 end; return 0"
_TAKE_RESTART = "if redis.call('get', KEYS[1]) == ARGV[1] then redis.call('del', KEYS[1]); return 1 end; return 0"
_CLEAR_STALE_RESTART = "local cur = redis.call('get', KEYS[1]); if cur and cur ~= ARGV[1] then return redis.call('del', KEYS[1]) end; return 0"

_r = redis.from_url(settings.redis_url)
_default_r = _r
_loop_clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, redis.Redis] = weakref.WeakKeyDictionary()
_here: set[str] = set()
_owned: dict[str, str] = {}


def _client(r=None):
    if r is not None:
        return r
    if _r is not _default_r:
        return _r
    loop = asyncio.get_running_loop()
    client = _loop_clients.get(loop)
    if client is None:
        client = redis.from_url(settings.redis_url)
        _loop_clients[loop] = client
    return client


class RunOwnershipLost(Exception):
    """The worker lost its ownership lease for a run and stopped acting on it."""


class RunLease:
    def __init__(self, run_id: str, token: str) -> None:
        self.run_id = run_id
        self.token = token
        self._lost = False

    @property
    def lost(self) -> bool:
        return self._lost


def _beat_key(run_id: str) -> str:
    return f"run-beat:{run_id}"


def _owner_key(run_id: str) -> str:
    return f"run-owner:{run_id}"


def _restart_key(run_id: str) -> str:
    return f"run-restart:{run_id}"


def _suspect_key(run_id: str) -> str:
    return f"run-suspect:{run_id}"


async def _beat(run_id: str) -> None:
    try:
        await _client().set(_beat_key(run_id), "1", ex=BEAT_EXPIRES)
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


async def acquire_owner(run_id: str, r=None) -> tuple[str, float] | None:
    """The owner token and the time it was asked for, or None when another worker owns the run.
    Waits while Redis is down, and gives the lease back when the wait is cancelled."""
    client = _client(r)
    clock = asyncio.get_running_loop().time
    token = uuid4().hex

    async def ask() -> tuple[str, float] | None:
        asked = clock()
        taken = await client.eval(_HOLD_OWNER, 1, _owner_key(run_id), token, LEASE_TTL)
        return (token, asked) if taken else None

    try:
        return await until_redis_answers(ask)
    except asyncio.CancelledError:
        await release_owner(run_id, token, client)
        raise


async def release_owner(run_id: str, token: str, r=None) -> None:
    client = _client(r)
    try:
        async with asyncio.timeout(REDIS_ANSWER):
            await client.eval(_RELEASE_OWNER, 1, _owner_key(run_id), token)
    except Exception as exc:
        get_logger("liveness").warning("could not release ownership of run %s: %s", run_id, exc)


async def has_owner(run_id: str, r=None) -> bool:
    if run_id in _owned:
        return True
    client = _client(r)
    return bool(await client.exists(_owner_key(run_id)))


async def mark_restart(run_id: str, r=None) -> bool:
    client = _client(r)
    return bool(await client.eval(_MARK_RESTART, 2, _owner_key(run_id), _restart_key(run_id), RESTART_EXPIRES))


async def has_restart(run_id: str, r=None) -> bool:
    client = _client(r)
    try:
        return bool(await client.exists(_restart_key(run_id)))
    except Exception:
        return False


async def take_restart(run_id: str, token: str, r=None) -> bool:
    client = _client(r)
    try:
        return bool(await client.eval(_TAKE_RESTART, 1, _restart_key(run_id), token))
    except Exception:
        return False


async def clear_restart(run_id: str, r=None, *, except_token: str | None = None) -> None:
    client = _client(r)
    try:
        if except_token is not None:
            await client.eval(_CLEAR_STALE_RESTART, 1, _restart_key(run_id), except_token)
        else:
            await client.delete(_restart_key(run_id))
    except Exception:
        pass


@contextlib.asynccontextmanager
async def owning(run_id: str, r=None) -> AsyncIterator[RunLease | None]:
    """Hold the single-owner lease for a run with heartbeat renewal, releasing it on clean exit.
    Yields None when another live worker already owns the run, and raises RunOwnershipLost if the
    lease is taken over or cannot be renewed before expiry."""
    client = _client(r)
    loop = asyncio.get_running_loop()
    clock = loop.time
    lease_time = LEASE_TTL - LEASE_MARGIN
    held = await acquire_owner(run_id, client)
    if held is None:
        yield None
        return
    token, asked_at = held
    deadline = asked_at + lease_time
    run_lease = RunLease(run_id, token)
    if clock() >= deadline:
        run_lease._lost = True
        await release_owner(run_id, token, client)
        raise RunOwnershipLost(run_id)
    _owned[run_id] = token
    lease = asyncio.timeout_at(deadline + 1)

    def on_expire() -> None:
        run_lease._lost = True
        lease.reschedule(clock())

    timer = loop.call_at(deadline, on_expire)

    async def renew() -> None:
        nonlocal timer
        delay = LEASE_RENEW
        while True:
            await asyncio.sleep(delay)
            asked = clock()
            try:
                async with asyncio.timeout(REDIS_ANSWER):
                    kept = await client.eval(_HOLD_OWNER, 1, _owner_key(run_id), token, LEASE_TTL)
            except Exception as exc:
                get_logger("liveness").warning("could not renew ownership of run %s: %s", run_id, exc)
                delay = REDIS_RETRY
                continue
            if lease.expired() or run_lease.lost:
                return
            if not kept:
                timer.cancel()
                run_lease._lost = True
                lease.reschedule(clock())
                return
            next_deadline = asked + lease_time
            timer.cancel()
            timer = loop.call_at(next_deadline, on_expire)
            lease.reschedule(next_deadline + 1)
            delay = LEASE_RENEW

    try:
        async with lease:
            task = asyncio.create_task(renew())
            try:
                yield run_lease
            finally:
                timer.cancel()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    except TimeoutError as exc:
        if lease.expired():
            run_lease._lost = True
            raise RunOwnershipLost(run_id) from exc
        raise
    finally:
        timer.cancel()
        if _owned.get(run_id) == token:
            del _owned[run_id]
        await release_owner(run_id, token, client)


async def alive(r, run_id: str) -> bool:
    return (
        run_id in _here
        or run_id in _owned
        or bool(await r.exists(_beat_key(run_id)))
        or bool(await r.exists(_owner_key(run_id)))
    )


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


async def waiting_for_worker(r) -> set[str]:
    return await _waiting_for_a_worker(r, await _queued_jobs(r))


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
