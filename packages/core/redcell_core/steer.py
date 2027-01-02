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


async def clear_awaiting_if(run_id: str, token: str | None) -> bool:
    """Take the open question this token names. True for the one caller that took it."""
    if token is None:
        return False
    try:
        return bool(await _r.eval(_CLEAR_IF_SAME, 1, _awaiting_key(run_id), token))
    except Exception:
        return False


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


_BROWSER_TTL = 86400
_BROWSER_REV_TTL = 30 * 24 * 3600


def _browser_owner_key(session_id: str) -> str:
    return f"browser_owner:{session_id}"


def _browser_holder_key(session_id: str) -> str:
    return f"browser_holder:{session_id}"


def _browser_holder_login_key(session_id: str) -> str:
    return f"browser_holder_login:{session_id}"


def _browser_rev_key(session_id: str) -> str:
    return f"browser_rev:{session_id}"


def _browser_released_key(session_id: str, claim: str) -> str:
    return f"browser_released:{session_id}:{claim}"


def _browser_login_sessions_key(login_id: str) -> str:
    return f"browser_login_sessions:{login_id}"


def _browser_login_ended_key(login_id: str) -> str:
    return f"browser_login_ended:{login_id}"


_TAKE_BROWSER = """
if (ARGV[1] ~= '' and redis.call('exists', KEYS[3]) == 1)
   or (ARGV[4] ~= '' and redis.call('exists', KEYS[6]) == 1) then
  return {
    redis.call('get', KEYS[1]) or 'agent',
    redis.call('get', KEYS[2]) or '',
    tonumber(redis.call('get', KEYS[7]) or '0')
  }
end
redis.call('set', KEYS[1], 'operator', 'ex', ARGV[2])
if ARGV[1] == '' then
  redis.call('del', KEYS[2])
else
  redis.call('set', KEYS[2], ARGV[1], 'ex', ARGV[2])
end
if ARGV[4] == '' then
  redis.call('del', KEYS[4])
else
  redis.call('set', KEYS[4], ARGV[4], 'ex', ARGV[2])
  redis.call('sadd', KEYS[5], ARGV[5])
  redis.call('expire', KEYS[5], ARGV[2])
end
local rev = redis.call('incr', KEYS[7])
redis.call('expire', KEYS[7], ARGV[6])
return {'operator', ARGV[1], rev}
"""

_RELEASE_BROWSER = """
if ARGV[1] ~= '' then
  redis.call('set', KEYS[3], '1', 'ex', ARGV[2])
end
if ARGV[3] == '1' and redis.call('get', KEYS[2]) ~= ARGV[1] then
  return {
    redis.call('get', KEYS[1]) or 'agent',
    redis.call('get', KEYS[2]) or '',
    tonumber(redis.call('get', KEYS[7]) or '0')
  }
end
redis.call('set', KEYS[1], 'agent', 'ex', ARGV[2])
redis.call('del', KEYS[2])
redis.call('del', KEYS[4])
local rev = redis.call('incr', KEYS[7])
redis.call('expire', KEYS[7], ARGV[6])
return {'agent', '', rev}
"""

_RELEASE_BROWSER_FOR_LOGIN = """
if redis.call('get', KEYS[3]) ~= ARGV[1] then
  return {0, tonumber(redis.call('get', KEYS[4]) or '0')}
end
redis.call('set', KEYS[1], 'agent', 'ex', ARGV[2])
redis.call('del', KEYS[2])
redis.call('del', KEYS[3])
local rev = redis.call('incr', KEYS[4])
redis.call('expire', KEYS[4], ARGV[3])
return {1, rev}
"""


async def set_browser_state_with_rev(
    session_id: str,
    owner: str,
    claim: str | None = None,
    *,
    if_held: bool = False,
    login_id: str | None = None,
) -> tuple[str, str | None, int] | None:
    """Persist who holds the browser (operator/agent) and return the stored (owner, claim, rev),
    or None on failure so the caller does not report a take/release that was never stored.

    A claim names one take. Once a claim is released or its login ended, a late take with it
    changes nothing. With if_held, a release only applies while that claim holds the browser."""
    script = _TAKE_BROWSER if owner == "operator" else _RELEASE_BROWSER
    held_by = claim or ""
    login = login_id or ""
    try:
        result = await _r.eval(
            script,
            7,
            _browser_owner_key(session_id),
            _browser_holder_key(session_id),
            _browser_released_key(session_id, held_by),
            _browser_holder_login_key(session_id),
            _browser_login_sessions_key(login),
            _browser_login_ended_key(login),
            _browser_rev_key(session_id),
            held_by,
            _BROWSER_TTL,
            "1" if if_held else "0",
            login,
            session_id,
            _BROWSER_REV_TTL,
        )
    except Exception:
        return None
    if not isinstance(result, (list, tuple)) or len(result) < 3:
        return None
    try:
        stored_rev = int(result[2])
    except (TypeError, ValueError):
        return None
    stored_owner = str(result[0] or "agent")
    stored_claim = str(result[1]) if result[1] else None
    return stored_owner, stored_claim, stored_rev


async def set_browser_state(
    session_id: str,
    owner: str,
    claim: str | None = None,
    *,
    if_held: bool = False,
    login_id: str | None = None,
) -> tuple[str, str | None] | None:
    """Persist who holds the browser and return the stored (owner, claim), or None on failure."""
    state = await set_browser_state_with_rev(
        session_id, owner, claim, if_held=if_held, login_id=login_id,
    )
    if state is None:
        return None
    return state[0], state[1]


async def set_browser_owner(
    session_id: str,
    owner: str,
    claim: str | None = None,
    *,
    if_held: bool = False,
    login_id: str | None = None,
) -> str | None:
    state = await set_browser_state(session_id, owner, claim, if_held=if_held, login_id=login_id)
    return state[0] if state is not None else None


async def get_browser_state_snapshot(session_id: str) -> tuple[str, str | None, int] | None:
    """Read (owner, claim, rev) for a session, or None if Redis could not be read."""
    try:
        owner, holder, rev_raw = await _r.mget([
            _browser_owner_key(session_id),
            _browser_holder_key(session_id),
            _browser_rev_key(session_id),
        ])
        rev = int(rev_raw) if rev_raw is not None else 0
        return (owner or "agent", holder or None, rev)
    except Exception:
        return None


async def get_browser_state(session_id: str) -> tuple[str, str | None]:
    snapshot = await get_browser_state_snapshot(session_id)
    if snapshot is None:
        return ("agent", None)
    return snapshot[0], snapshot[1]


async def get_browser_owner(session_id: str) -> str:
    try:
        return (await _r.get(_browser_owner_key(session_id))) or "agent"
    except Exception:
        return "agent"


async def release_browser_for_login_with_rev(login_id: str) -> list[tuple[str, int]]:
    """Release all browser sessions held by login_id, returning (session_id, rev) for each change.

    Only sessions whose eval succeeded are removed from the login's tracked set so failed
    sessions remain available for retry."""
    if not login_id:
        return []
    ended_ttl = max(_BROWSER_TTL, settings.jwt_ttl_hours * 3600)
    sessions_key = _browser_login_sessions_key(login_id)
    try:
        await _r.set(_browser_login_ended_key(login_id), "1", ex=ended_ttl)
        session_ids = list(await _r.smembers(sessions_key) or ())
    except Exception:
        return []
    released: list[tuple[str, int]] = []
    processed: list[str] = []
    for sid in session_ids:
        try:
            result = await _r.eval(
                _RELEASE_BROWSER_FOR_LOGIN,
                4,
                _browser_owner_key(sid),
                _browser_holder_key(sid),
                _browser_holder_login_key(sid),
                _browser_rev_key(sid),
                login_id,
                _BROWSER_TTL,
                _BROWSER_REV_TTL,
            )
        except Exception:
            continue
        if not isinstance(result, (list, tuple)) or len(result) < 2:
            continue
        changed, rev_raw = result[0], result[1]
        try:
            rev = int(rev_raw)
        except (TypeError, ValueError):
            continue
        processed.append(sid)
        if changed:
            released.append((sid, rev))
    if processed:
        with contextlib.suppress(Exception):
            await _r.srem(sessions_key, *processed)
    return released


async def release_browser_for_login(login_id: str) -> list[str]:
    return [sid for sid, _rev in await release_browser_for_login_with_rev(login_id)]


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


ANSWER_LOCK_TTL = 60
ANSWER_LOCK_RENEW = 20
ANSWER_LOCK_MARGIN = 10
_HOLD_UNLESS_TAKEN = """
local holder = redis.call('get', KEYS[1])
if holder and holder ~= ARGV[1] then return 0 end
redis.call('set', KEYS[1], ARGV[1], 'ex', ARGV[2])
return 1
"""


def _answering_key(run_id: str) -> str:
    return f"answering:{run_id}"


async def begin_answering(run_id: str) -> str | None:
    """Take the chat of a run that is not live, so its messages are answered one at a time. None while
    another message is being answered. Without Redis nobody can tell, so the answer goes ahead."""
    token = secrets.token_hex(8)
    try:
        return token if await _r.set(_answering_key(run_id), token, nx=True, ex=ANSWER_LOCK_TTL) else None
    except Exception:
        return token


async def wait_to_answer(run_id: str) -> str | None:
    """Like `begin_answering`, but waits while Redis is down instead of going ahead, so that only one worker
    at a time answers what is queued."""
    token = secrets.token_hex(8)
    taken = await until_redis_answers(
        lambda: _r.set(_answering_key(run_id), token, nx=True, ex=ANSWER_LOCK_TTL))
    return token if taken else None


async def end_answering(run_id: str, token: str) -> None:
    try:
        await _r.eval(_CLEAR_IF_SAME, 1, _answering_key(run_id), token)
    except Exception:
        pass


async def answering(run_id: str) -> bool:
    try:
        return bool(await _r.exists(_answering_key(run_id)))
    except Exception:
        return False


class AnsweringLost(Exception):
    """The chat could not be kept, so the answer that held it was stopped."""


@contextlib.asynccontextmanager
async def keeping_answering(run_id: str, token: str) -> AsyncIterator[None]:
    """Hold the chat taken with `begin_answering` while the block runs, then let it go. The block is cancelled and
    AnsweringLost raised when someone else has the chat, or before they could because Redis did not renew it.
    A chat nobody holds is taken again, which also covers a token Redis never recorded."""
    try:
        async with _keeping(_answering_key(run_id), token, AnsweringLost(run_id), ttl=ANSWER_LOCK_TTL,
                            every=ANSWER_LOCK_RENEW, margin=ANSWER_LOCK_MARGIN, renewal=_HOLD_UNLESS_TAKEN):
            yield
    finally:
        await end_answering(run_id, token)


REPLY_STOP_TTL = 900
REPLY_STOP_POLL = 0.5


class ReplyStopped(Exception):
    """The operator stopped the reply that was being produced."""


def _reply_stop_key(run_id: str) -> str:
    return f"reply-stop:{run_id}"


async def stop_reply(run_id: str, message_id: str) -> bool:
    """Ask for the reply to this message to be stopped; False when Redis did not keep it. Naming the message
    keeps a late request from stopping the reply to the next one."""
    try:
        await _r.set(_reply_stop_key(run_id), message_id, ex=REPLY_STOP_TTL)
        return True
    except Exception:
        return False


async def reply_stopped(run_id: str, message_ids: set[str]) -> bool:
    if not message_ids:
        return False
    try:
        return await _r.get(_reply_stop_key(run_id)) in message_ids
    except Exception:
        return False


async def unless_stopped[T](run_id: str, message_ids: set[str], work: Callable[[], Awaitable[T]]) -> T:
    """Do a part of the reply to these messages. It is cancelled and ReplyStopped raised once the operator stops
    the reply, also when that happened just before or just after the work."""
    if await reply_stopped(run_id, message_ids):
        raise ReplyStopped(run_id)
    task = asyncio.ensure_future(work())
    try:
        while not (await asyncio.wait({task}, timeout=REPLY_STOP_POLL))[0]:
            if await reply_stopped(run_id, message_ids):
                raise ReplyStopped(run_id)
        if await reply_stopped(run_id, message_ids):
            raise ReplyStopped(run_id)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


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


async def until_redis_answers[T](ask: Callable[[], Awaitable[T]]) -> T:
    while True:
        try:
            async with asyncio.timeout(REDIS_ANSWER):
                return await ask()
        except Exception as exc:
            get_logger("steer").warning("waiting for Redis: %s", exc)
        await asyncio.sleep(REDIS_RETRY)


async def acquire_planning(run_id: str) -> str | None:
    """The owner token of the planning lock, or None when another turn holds it. Waits while Redis is down.
    The run counts as pending from here until its turn releases the lock."""
    token = uuid.uuid4().hex
    taken = await until_redis_answers(lambda: _r.eval(
        _TAKE_PLANNING, 2, _planning_lock_key(run_id), _PENDING_PLANNING_KEY, token, PLANNING_LOCK_TTL, run_id))
    return token if taken else None


@contextlib.asynccontextmanager
async def _keeping(key: str, token: str, lost: Exception, *, ttl: float, every: float, margin: float,
                   renewal: str) -> AsyncIterator[None]:
    """Renew a lock while the block runs. The block is cancelled and `lost` raised when someone else has the lock,
    or before it can expire because Redis did not renew it."""
    clock = asyncio.get_running_loop().time
    lease_time = ttl - margin

    async def renew(lease: asyncio.Timeout) -> None:
        delay = every
        while True:
            await asyncio.sleep(delay)
            asked = clock()
            try:
                async with asyncio.timeout(REDIS_ANSWER):
                    kept = await _r.eval(renewal, 1, key, token, ttl)
            except Exception as exc:
                get_logger("steer").warning("could not renew %s: %s", key, exc)
                delay = REDIS_RETRY
                continue
            if lease.expired():
                return
            if not kept:
                lease.reschedule(clock())
                return
            lease.reschedule(asked + lease_time)
            delay = every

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
            raise lost from exc
        raise


@contextlib.asynccontextmanager
async def keeping_planning(run_id: str, token: str) -> AsyncIterator[None]:
    """Renew the planning lock while the block runs. The block is cancelled and PlanningLockLost raised when
    someone else has the lock, or before it can expire because Redis did not renew it."""
    async with _keeping(_planning_lock_key(run_id), token, PlanningLockLost(run_id), ttl=PLANNING_LOCK_TTL,
                        every=PLANNING_LOCK_RENEW, margin=PLANNING_LOCK_MARGIN, renewal=_EXPIRE_IF_SAME):
        yield


async def release_planning(run_id: str, token: str) -> None:
    try:
        async with asyncio.timeout(REDIS_ANSWER):
            await _r.eval(_RELEASE_PLANNING, 2, _planning_lock_key(run_id), _PENDING_PLANNING_KEY, token, run_id)
    except Exception as exc:
        get_logger("steer").warning("could not release the planning lock of run %s: %s", run_id, exc)


async def planning_running(run_id: str) -> bool:
    try:
        return bool(await _r.exists(_planning_lock_key(run_id)))
    except Exception:
        return False


async def pending_planning() -> list[str]:
    """The runs whose planning turn has not finished, including those whose worker died."""
    return sorted(await _r.smembers(_PENDING_PLANNING_KEY))


async def mark_planning_dirty(run_id: str, only_if_marked: bool = False) -> bool:
    """Say that operator input is waiting. With only_if_marked, False when a turn has already taken it."""
    return bool(await until_redis_answers(lambda: _r.set(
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
