"""Cross-process coordination between the API and the worker (requires shared Redis).

- steer queue: operator directives the orchestrator reads at each plan step. They leave the
  queue once that step is saved. Executor reports are held the same way.
- awaiting flag: set while blocked on an ask_operator question, so the next
  operator message is routed as the answer, not a new directive."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

import redis.asyncio as redis

from .config import settings
from .logs import get_logger
from .signing import nonce_if_valid, signed

_r = redis.from_url(settings.redis_url, decode_responses=True)

REPORTS_TTL = 30 * 24 * 3600


def _steer_key(run_id: str) -> str:
    return f"steer:{run_id}"


def _reports_key(run_id: str) -> str:
    return f"executor-reports:{run_id}"


def _awaiting_key(run_id: str) -> str:
    return f"awaiting:{run_id}"


def _approved_tools_key(run_id: str) -> str:
    return f"run-approved-tools:{run_id}"


async def approve_tool_for_run(run_id: str, tool_name: str) -> None:
    if not run_id or not tool_name:
        return
    try:
        key = _approved_tools_key(run_id)
        await _r.sadd(key, tool_name)
        await _r.expire(key, 86400)
    except Exception:
        pass


async def is_tool_approved_for_run(run_id: str, tool_name: str) -> bool:
    if not run_id or not tool_name:
        return False
    try:
        return bool(await _r.sismember(_approved_tools_key(run_id), tool_name))
    except Exception:
        return False


async def clear_approved_tools(run_id: str) -> None:
    if not run_id:
        return
    try:
        await _r.delete(_approved_tools_key(run_id))
    except Exception:
        pass


async def push_steer(run_id: str, text: str, *,
                     attachments: list[dict] | None = None,
                     priority: bool = False,
                     playbooks: list[str] | None = None,
                     message_id: str | None = None) -> bool:
    """Queue an operator directive; False when Redis did not keep it."""
    try:
        payload = json.dumps(signed(_steer_key(run_id), {
            "id": uuid.uuid4().hex, "text": text, "attachments": attachments or [], "priority": priority,
            "playbooks": playbooks or [], "message_id": message_id}))
        await _r.rpush(_steer_key(run_id), payload)
        return True
    except Exception:
        return False


async def read_steer(run_id: str) -> list[dict]:
    """The queued directives in order. They stay queued until `ack_steer` gets their ids.
    One without a valid signature is dropped from the queue."""
    key = _steer_key(run_id)
    out: list[dict] = []
    try:
        for value in await _r.lrange(key, 0, -1):
            parsed = _parsed(value)
            if nonce_if_valid(key, parsed) and parsed.get("id"):
                out.append(parsed)
                continue
            await _r.lrem(key, 1, value)
            get_logger("steer").warning("dropped an operator directive without a valid signature in run %s", run_id)
    except Exception:
        return []
    return out


def _parsed(value: str) -> dict | None:
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def ack_steer(run_id: str, ids: list[str]) -> bool:
    """Take used directives off the queue; False when Redis could not."""
    done = set(ids)
    try:
        for value in await _r.lrange(_steer_key(run_id), 0, -1):
            if ((_parsed(value) or {}).get("id")) in done:
                await _r.lrem(_steer_key(run_id), 1, value)
        return True
    except Exception:
        return False


async def keep_report(run_id: str, entry: dict) -> bool:
    """Hold an executor report until the orchestrator has used it; False when Redis did not keep it."""
    try:
        key = _reports_key(run_id)
        await _r.hset(key, entry["id"], json.dumps({**entry, "at": time.time()}, default=str))
        await _r.expire(key, REPORTS_TTL)
        return True
    except Exception:
        return False


async def kept_reports(run_id: str) -> list[dict]:
    try:
        entries = [json.loads(v) for v in (await _r.hgetall(_reports_key(run_id))).values()]
    except Exception:
        return []
    return sorted(entries, key=lambda e: e.get("at") or 0)


async def ack_reports(run_id: str, ids: list[str]) -> bool:
    """Drop used executor reports; False when Redis could not."""
    try:
        await _r.hdel(_reports_key(run_id), *ids)
        return True
    except Exception:
        return False


async def set_awaiting(run_id: str, on: bool, *, message_id: str | None = None,
                       asked_at: str | None = None, question: str | None = None) -> None:
    try:
        if on:
            value = json.dumps({"messageId": message_id, "askedAt": asked_at,
                                "question": (question or "")[:280]})
            await _r.set(_awaiting_key(run_id), value, ex=900)
        else:
            await _r.delete(_awaiting_key(run_id))
    except Exception:
        pass


async def is_awaiting(run_id: str) -> bool:
    try:
        return bool(await _r.get(_awaiting_key(run_id)))
    except Exception:
        return False


_CLEAR_IF_SAME = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


async def awaiting_token(run_id: str) -> str | None:
    try:
        return await _r.get(_awaiting_key(run_id))
    except Exception:
        return None


async def clear_awaiting_if(run_id: str, token: str | None) -> None:
    if token is None:
        return
    try:
        await _r.eval(_CLEAR_IF_SAME, 1, _awaiting_key(run_id), token)
    except Exception:
        pass


def _parse_awaiting(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        data = None
    if not isinstance(data, dict):
        return {"messageId": None, "askedAt": None, "question": ""}
    return {"messageId": data.get("messageId"), "askedAt": data.get("askedAt"),
            "question": data.get("question") or ""}


async def get_awaiting(run_id: str) -> dict | None:
    try:
        return _parse_awaiting(await _r.get(_awaiting_key(run_id)))
    except Exception:
        return None


async def awaiting_many(run_ids: list[str]) -> dict[str, dict]:
    if not run_ids:
        return {}
    try:
        values = await _r.mget([_awaiting_key(rid) for rid in run_ids])
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for rid, raw in zip(run_ids, values, strict=True):
        parsed = _parse_awaiting(raw)
        if parsed is not None:
            out[rid] = parsed
    return out


def _browser_owner_key(session_id: str) -> str:
    return f"browser_owner:{session_id}"


def _browser_holder_key(session_id: str) -> str:
    return f"browser_holder:{session_id}"


def _browser_released_key(session_id: str, claim: str) -> str:
    return f"browser_released:{session_id}:{claim}"


_TAKE_BROWSER = """
if ARGV[1] ~= '' and redis.call('exists', KEYS[3]) == 1 then
  return redis.call('get', KEYS[1]) or 'agent'
end
redis.call('set', KEYS[1], 'operator', 'ex', ARGV[2])
if ARGV[1] == '' then
  redis.call('del', KEYS[2])
else
  redis.call('set', KEYS[2], ARGV[1], 'ex', ARGV[2])
end
return 'operator'
"""

_RELEASE_BROWSER = """
if ARGV[1] ~= '' then
  redis.call('set', KEYS[3], '1', 'ex', ARGV[2])
end
if ARGV[3] == '1' and redis.call('get', KEYS[2]) ~= ARGV[1] then
  return redis.call('get', KEYS[1]) or 'agent'
end
redis.call('set', KEYS[1], 'agent', 'ex', ARGV[2])
redis.call('del', KEYS[2])
return 'agent'
"""


async def set_browser_owner(
    session_id: str, owner: str, claim: str | None = None, *, if_held: bool = False
) -> str | None:
    """Persist who holds the browser (operator/agent) and return the owner that is stored now,
    or None on failure so the caller does not report a take/release that was never stored.

    A claim names one take. Once a claim is released, a late take with it changes nothing.
    With if_held, a release only applies while that claim holds the browser."""
    script = _TAKE_BROWSER if owner == "operator" else _RELEASE_BROWSER
    held_by = claim or ""
    try:
        return await _r.eval(
            script, 3, _browser_owner_key(session_id), _browser_holder_key(session_id),
            _browser_released_key(session_id, held_by), held_by, 86400, "1" if if_held else "0",
        )
    except Exception:
        return None


async def get_browser_owner(session_id: str) -> str:
    try:
        return (await _r.get(_browser_owner_key(session_id))) or "agent"
    except Exception:
        return "agent"


def _compact_key(run_id: str) -> str:
    return f"compact:{run_id}"


def _compacting_key(run_id: str) -> str:
    return f"compacting:{run_id}"


async def request_compact(run_id: str, focus: str | None = None) -> bool:
    """Ask for the main agent's context to be compacted before its next model call."""
    try:
        await _r.set(_compact_key(run_id), json.dumps({"focus": (focus or "").strip()}), ex=86400)
        return True
    except Exception:
        return False


async def take_compact(run_id: str) -> dict | None:
    try:
        raw = await _r.getdel(_compact_key(run_id))
        return {"focus": str(json.loads(raw).get("focus") or "")} if raw else None
    except Exception:
        return None


async def compact_requested(run_id: str) -> bool:
    try:
        return bool(await _r.exists(_compact_key(run_id)))
    except Exception:
        return False


async def begin_compacting(run_id: str) -> str | None:
    """Hold a run's saved conversation while it is compacted outside the run. Returns the token that
    releases it, or None when someone else holds it or Redis could not say."""
    token = secrets.token_hex(8)
    try:
        return token if await _r.set(_compacting_key(run_id), token, nx=True, ex=600) else None
    except Exception:
        return None


async def end_compacting(run_id: str, token: str) -> None:
    try:
        await _r.eval(_CLEAR_IF_SAME, 1, _compacting_key(run_id), token)
    except Exception:
        pass


async def compacting(run_id: str) -> bool:
    try:
        return bool(await _r.exists(_compacting_key(run_id)))
    except Exception:
        return False


PLANNING_LOCK_TTL = 60
PLANNING_LOCK_RENEW = 20
PLANNING_LOCK_MARGIN = 10
PLANNING_DIRTY_TTL = 900
REDIS_ANSWER = 5
REDIS_RETRY = 2
_PENDING_PLANNING_KEY = "planning-pending"
_TAKE_PLANNING = """
local holder = redis.call('get', KEYS[1])
if holder and holder ~= ARGV[1] then return 0 end
redis.call('set', KEYS[1], ARGV[1], 'ex', ARGV[2])
redis.call('sadd', KEYS[2], ARGV[3])
return 1
"""
_RELEASE_PLANNING = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('del', KEYS[1])
redis.call('srem', KEYS[2], ARGV[2])
return 1
"""
_EXPIRE_IF_SAME = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) end return 0"


class PlanningLockLost(Exception):
    """The planning lock could not be kept, so the turn that held it was stopped."""


def _planning_lock_key(run_id: str) -> str:
    return f"planning-lock:{run_id}"


def _planning_dirty_key(run_id: str) -> str:
    return f"planning-dirty:{run_id}"


async def _until_redis_answers[T](ask: Callable[[], Awaitable[T]]) -> T:
    while True:
        try:
            async with asyncio.timeout(REDIS_ANSWER):
                return await ask()
        except Exception as exc:
            get_logger("steer").warning("planning waits for Redis: %s", exc)
        await asyncio.sleep(REDIS_RETRY)


async def acquire_planning(run_id: str) -> str | None:
    """The owner token of the planning lock, or None when another turn holds it. Waits while Redis is down.
    The run counts as pending from here until its turn releases the lock."""
    token = uuid.uuid4().hex
    taken = await _until_redis_answers(lambda: _r.eval(
        _TAKE_PLANNING, 2, _planning_lock_key(run_id), _PENDING_PLANNING_KEY, token, PLANNING_LOCK_TTL, run_id))
    return token if taken else None


@contextlib.asynccontextmanager
async def keeping_planning(run_id: str, token: str) -> AsyncIterator[None]:
    """Renew the planning lock while the block runs. The block is cancelled and PlanningLockLost raised when
    someone else has the lock, or before it can expire because Redis did not renew it."""
    clock = asyncio.get_running_loop().time
    lease_time = PLANNING_LOCK_TTL - PLANNING_LOCK_MARGIN

    async def renew(lease: asyncio.Timeout) -> None:
        delay = PLANNING_LOCK_RENEW
        while True:
            await asyncio.sleep(delay)
            asked = clock()
            try:
                async with asyncio.timeout(REDIS_ANSWER):
                    kept = await _r.eval(_EXPIRE_IF_SAME, 1, _planning_lock_key(run_id), token, PLANNING_LOCK_TTL)
            except Exception as exc:
                get_logger("steer").warning("could not renew the planning lock of run %s: %s", run_id, exc)
                delay = REDIS_RETRY
                continue
            if lease.expired():
                return
            if not kept:
                lease.reschedule(clock())
                return
            lease.reschedule(asked + lease_time)
            delay = PLANNING_LOCK_RENEW

    lease = asyncio.timeout(lease_time)
    try:
        async with lease:
            task = asyncio.create_task(renew(lease))
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    except TimeoutError as exc:
        if lease.expired():
            raise PlanningLockLost(run_id) from exc
        raise


async def release_planning(run_id: str, token: str) -> None:
    try:
        async with asyncio.timeout(REDIS_ANSWER):
            await _r.eval(_RELEASE_PLANNING, 2, _planning_lock_key(run_id), _PENDING_PLANNING_KEY, token, run_id)
    except Exception as exc:
        get_logger("steer").warning("could not release the planning lock of run %s: %s", run_id, exc)


async def pending_planning() -> list[str]:
    """The runs whose planning turn has not finished, including those whose worker died."""
    return sorted(await _r.smembers(_PENDING_PLANNING_KEY))


async def mark_planning_dirty(run_id: str, only_if_marked: bool = False) -> bool:
    """Say that operator input is waiting. With only_if_marked, False when a turn has already taken it."""
    return bool(await _until_redis_answers(lambda: _r.set(
        _planning_dirty_key(run_id), "1", ex=PLANNING_DIRTY_TTL, xx=only_if_marked)))


async def clear_planning_dirty(run_id: str) -> None:
    try:
        await _r.delete(_planning_dirty_key(run_id))
    except Exception:
        pass


async def planning_dirty(run_id: str) -> bool:
    try:
        return bool(await _r.get(_planning_dirty_key(run_id)))
    except Exception:
        return False
