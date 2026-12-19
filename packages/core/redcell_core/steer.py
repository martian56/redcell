"""Cross-process coordination between the API and the worker (requires shared Redis).

- steer queue: operator directives the orchestrator drains at each plan step.
- awaiting flag: set while blocked on an ask_operator question, so the next
  operator message is routed as the answer, not a new directive."""

from __future__ import annotations

import json

import redis.asyncio as redis

from .config import settings

_r = redis.from_url(settings.redis_url, decode_responses=True)


def _steer_key(run_id: str) -> str:
    return f"steer:{run_id}"


def _awaiting_key(run_id: str) -> str:
    return f"awaiting:{run_id}"


async def push_steer(run_id: str, text: str, *,
                     attachments: list[dict] | None = None,
                     priority: bool = False,
                     playbooks: list[str] | None = None,
                     message_id: str | None = None) -> bool:
    """Queue an operator directive; False when Redis did not keep it."""
    try:
        payload = json.dumps({"text": text, "attachments": attachments or [],
                              "priority": priority, "playbooks": playbooks or [],
                              "message_id": message_id})
        await _r.rpush(_steer_key(run_id), payload)
        return True
    except Exception:
        return False


async def drain_steer(run_id: str) -> list[dict]:
    out: list[dict] = []
    try:
        while True:
            v = await _r.lpop(_steer_key(run_id))
            if v is None:
                break
            try:
                parsed = json.loads(v)
                if isinstance(parsed, dict):
                    out.append(parsed)
                else:
                    out.append({"text": str(v), "attachments": [], "priority": False})
            except (json.JSONDecodeError, TypeError):
                out.append({"text": str(v), "attachments": [], "priority": False})
    except Exception:
        pass
    return out


async def set_awaiting(run_id: str, on: bool) -> None:
    try:
        if on:
            await _r.set(_awaiting_key(run_id), "1", ex=900)
        else:
            await _r.delete(_awaiting_key(run_id))
    except Exception:
        pass


async def is_awaiting(run_id: str) -> bool:
    try:
        return bool(await _r.get(_awaiting_key(run_id)))
    except Exception:
        return False


def _browser_owner_key(session_id: str) -> str:
    return f"browser_owner:{session_id}"


async def set_browser_owner(session_id: str, owner: str) -> bool:
    """Persist who holds the browser (operator/agent). Returns False on failure so
    the caller does not report a successful take/release that was never stored."""
    try:
        await _r.set(_browser_owner_key(session_id), owner, ex=86400)
        return True
    except Exception:
        return False


async def get_browser_owner(session_id: str) -> str:
    try:
        return (await _r.get(_browser_owner_key(session_id))) or "agent"
    except Exception:
        return "agent"


def _planning_lock_key(run_id: str) -> str:
    return f"planning-lock:{run_id}"


def _planning_dirty_key(run_id: str) -> str:
    return f"planning-dirty:{run_id}"


async def acquire_planning(run_id: str) -> bool:
    try:
        return bool(await _r.set(_planning_lock_key(run_id), "1", nx=True, ex=900))
    except Exception:
        return True


async def release_planning(run_id: str) -> None:
    try:
        await _r.delete(_planning_lock_key(run_id))
    except Exception:
        pass


async def mark_planning_dirty(run_id: str) -> None:
    try:
        await _r.set(_planning_dirty_key(run_id), "1", ex=900)
    except Exception:
        pass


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
