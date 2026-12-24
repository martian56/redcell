"""Gives every knowledge entry and run summary a vector from the embedding model in use.

Works in small batches and keeps no state of its own: a row is done when it carries the label of the
active model, so a job that was cut short, or a model that changed half way, simply goes on.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from functools import partial

import redis.asyncio as redis

from . import cache
from .config import settings
from .db import session_scope
from .embedding_scores import LOCAL, Embedding
from .engine import embeddings
from .engine.embeddings import EmbeddingTarget, problem_key
from .local_embedder import embedder
from .logs import get_logger
from .repositories import memory as memory_repo

BATCH = 16
LOCK = "redcell:embed:lock"
LOCK_SECONDS = 180
PROBLEM_SECONDS = 900
MAX_PAUSE = 1.0
PROBE = "test"

_RENEW = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) end return 0"
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"

_log = get_logger("reindex")


class _LostLock(Exception):
    """Another job may have taken over."""


async def _keep_lock(client: redis.Redis, token: str) -> None:
    if not await client.eval(_RENEW, 1, LOCK, token, LOCK_SECONDS):
        raise _LostLock


async def _embed(texts: list[str], target: EmbeddingTarget,
                 keep_lock: Callable[[], Awaitable[None]]) -> tuple[list[Embedding | None], bool]:
    """A vector for each text, and whether the model still answers. When the batch fails its texts go one by one,
    and a plain word tells a model that is down from texts it refuses."""
    found = await embeddings.embed_texts(texts, target)
    if found is not None:
        return list(found), True
    out: list[Embedding | None] = [None] * len(texts)
    if target.provider == LOCAL:
        return out, False
    misses = 0
    for i, text in enumerate(texts):
        await keep_lock()
        out[i] = await embeddings.embed_text(text, target)
        misses = 0 if out[i] else misses + 1
        if misses == 2 or (misses and i == len(texts) - 1):
            await keep_lock()
            if not await embeddings.embed_text(PROBE, target):
                return out, False
            misses = 0
    return out, True


async def _report(target: EmbeddingTarget) -> None:
    reason = target.reason or (embedder.problem if target.provider == LOCAL else None)
    await cache.set_json(problem_key(target), {"reason": reason or "the provider did not answer"},
                         ttl=PROBLEM_SECONDS)


async def _index(client: redis.Redis, token: str) -> int:
    done, position, model = 0, (0, ""), None
    while True:
        target = await embeddings.active_target()
        if target.label != model:
            model, position = target.label, (0, "")
        async with session_scope() as s:
            rows = await memory_repo.next_unindexed(s, target.label, position, BATCH)
        if not rows:
            await cache.drop(problem_key(target))
            return done
        started = time.monotonic()
        try:
            vectors, answers = await _embed([r.text for r in rows], target, partial(_keep_lock, client, token))
        except _LostLock:
            return done
        async with session_scope() as s:
            for row, vector in zip(rows, vectors, strict=True):
                if vector:
                    done += await memory_repo.store_embedding(s, row, vector)
        if not answers:
            await _report(target)
            return done
        position = memory_repo.position_of(rows[-1])
        try:
            await _keep_lock(client, token)
        except _LostLock:
            return done
        if target.provider == LOCAL:
            await asyncio.sleep(min(MAX_PAUSE, time.monotonic() - started))


async def _waiting() -> bool:
    async with session_scope() as s:
        total, indexed = await memory_repo.index_counts(s, (await embeddings.target_for(s)).label)
    return indexed < total


async def reindex() -> int:
    """Index what is missing and return how many rows were indexed. Only one job works at a time."""
    client = redis.from_url(settings.redis_url, decode_responses=True)
    token, done = json.dumps(uuid.uuid4().hex), 0
    try:
        while await client.set(LOCK, token, nx=True, ex=LOCK_SECONDS):
            try:
                step = await _index(client, token)
            finally:
                await client.eval(_RELEASE, 1, LOCK, token)
            done += step
            if not step or not await _waiting():
                break
    finally:
        await client.aclose()
    if done:
        _log.info("indexed %s knowledge entries and run summaries", done)
    return done


async def running() -> bool:
    return bool(await cache.get_json(LOCK))


async def problem(target: EmbeddingTarget) -> str:
    """Why the model in use cannot embed, as far as this process or the worker knows."""
    if target.reason:
        return target.reason
    if target.provider == LOCAL and embedder.blocked_by:
        return embedder.blocked_by
    seen = await cache.get_json(problem_key(target))
    return str(seen.get("reason") or "") if seen else ""
