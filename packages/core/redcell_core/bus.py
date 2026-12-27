"""Redis pub/sub bus for live events. If Redis is unreachable at connect(), falls
back to an in-process pub/sub with an identical public API (single-node dev, tests).
In live mode connect() retries first, the fallback is logged, and ping() reports it as down."""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

import redis.asyncio as redis

from .config import settings
from .logs import get_logger

_log = get_logger("bus")


def events_channel(run_id: str) -> str:
    return f"events:{run_id}"


def agents_channel(run_id: str) -> str:
    """Context use, tokens and cost of a run's agents, sent after every model call."""
    return f"agents:{run_id}"


def chat_channel(run_id: str) -> str:
    return f"chat:{run_id}"


def shell_channel(shell_id: str) -> str:
    return f"shell:{shell_id}"


def shell_input_channel(shell_id: str) -> str:
    """Operator keystrokes headed *into* a shell (e.g. a caught reverse shell)."""
    return f"shellin:{shell_id}"


def control_channel(run_id: str) -> str:
    """Run control commands (pause/resume/stop) from the API to the worker."""
    return f"control:{run_id}"


def notifications_channel() -> str:
    return "notifications"


def vpn_control_channel() -> str:
    return "vpn:control"


def browser_channel(session_id: str) -> str:
    """Browser control-owner handoff (operator take/release) from the API to the worker."""
    return f"browser:{session_id}"


def interception_channel(event_id: str) -> str:
    return f"interception:{event_id}"


SHELL_BUFFER_MAX = 64 * 1024

SHELL_DIRTY_KEY = "shelldirty"
SHELL_FRESH_KEY = "shellfresh"

_UTF8_TRIM = """
local function trim(buf, max)
  local len = #buf
  if len <= max then return buf end
  buf = string.sub(buf, len - max + 1)
  local i = 1
  while i <= #buf do
    local b = string.byte(buf, i)
    if b < 128 or b >= 192 then break end
    i = i + 1
  end
  if i > 1 then buf = string.sub(buf, i) end
  return buf
end
"""

_SHELL_APPEND_TRIM = _UTF8_TRIM + """
local fresh = redis.call('EXISTS', KEYS[1]) == 0
redis.call('APPEND', KEYS[1], ARGV[1])
local max = tonumber(ARGV[2])
if redis.call('STRLEN', KEYS[1]) > max then
  redis.call('SET', KEYS[1], trim(redis.call('GET', KEYS[1]), max))
end
redis.call('SADD', KEYS[2], ARGV[3])
if fresh then redis.call('SADD', KEYS[3], ARGV[3]) end
redis.call('SET', KEYS[4], ARGV[4], 'NX')
local pos = string.format('%.0f', redis.call('INCRBY', KEYS[4], #ARGV[1]))
redis.call('PUBLISH', ARGV[5], string.char(0) .. pos .. string.char(0) .. ARGV[1])
"""

_SHELL_WITH_HISTORY = _UTF8_TRIM + """
local cur = redis.call('GET', KEYS[1]) or ''
local fresh = redis.call('SREM', KEYS[2], ARGV[3]) == 1
if ARGV[1] == '' or not fresh then return cur end
local buf = trim(ARGV[1] .. cur, tonumber(ARGV[2]))
redis.call('SET', KEYS[1], buf)
return buf
"""


def _is_shell_output(channel: str) -> bool:
    return channel.startswith("shell:")


def _first_position() -> int:
    return int(time.time()) << 20


def _pack_chunk(text: str, end: int) -> str:
    return f"\x00{end}\x00{text}"


def _unpack_chunk(raw: str) -> tuple[str, int | None]:
    if raw.startswith("\x00"):
        end, sep, text = raw[1:].partition("\x00")
        if sep and end.isdecimal():
            return text, int(end)
    return raw, None


def trim_shell_buffer(text: str, limit: int = SHELL_BUFFER_MAX) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    return encoded[-limit:].decode("utf-8", "ignore")


class _MemoryBackend:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._shellbufs: dict[str, str] = {}
        self._shellpos: dict[str, int] = {}
        self._dirty: set[str] = set()
        self._fresh: set[str] = set()

    async def publish(self, channel: str, message: str) -> None:
        if _is_shell_output(channel):
            sid = channel[6:]
            if sid not in self._shellbufs:
                self._fresh.add(sid)
            self._shellbufs[sid] = trim_shell_buffer(self._shellbufs.get(sid, "") + message)
            self._dirty.add(sid)
            end = self._shellpos.get(sid, _first_position()) + len(message.encode("utf-8"))
            self._shellpos[sid] = end
            message = _pack_chunk(message, end)
        for q in list(self._subs.get(channel, ())):
            q.put_nowait(message)

    async def subscribe(self, channel: str, ready: asyncio.Event | None = None) -> AsyncIterator[str]:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._subs[channel].add(q)
        if ready is not None:
            ready.set()
        try:
            while True:
                yield await q.get()
        finally:
            self._subs[channel].discard(q)


class Bus:
    def __init__(self, url: str) -> None:
        self._url = url
        self._redis: redis.Redis | None = None
        self._memory: _MemoryBackend | None = None
        self._fallback = False

    async def connect(self) -> None:
        live = settings.run_mode == "live"
        attempts = max(1, settings.redis_connect_attempts) if live else 1
        for attempt in range(1, attempts + 1):
            client = None
            try:
                client = redis.from_url(self._url, decode_responses=True)
                await client.ping()
            except Exception as exc:
                if client is not None:
                    await client.aclose()
                if attempt < attempts:
                    _log.warning("redis unavailable (attempt %d/%d): %s", attempt, attempts, exc)
                    await asyncio.sleep(settings.redis_connect_delay)
                    continue
                if live:
                    _log.error("redis unavailable after %d attempts (%s): using the in-memory bus, "
                               "which is not shared with other processes", attempts, exc)
                self._memory = _MemoryBackend()
                self._fallback = live
                return
            self._redis = client
            return

    async def close(self) -> None:
        client, self._redis, self._memory, self._fallback = self._redis, None, None, False
        if client is not None:
            await client.aclose()

    @property
    def transport(self) -> str:
        return "redis" if self._redis is not None else "memory"

    @property
    def is_fallback(self) -> bool:
        return self._fallback

    async def ping(self) -> bool:
        if self._redis is not None:
            try:
                return bool(await self._redis.ping())
            except Exception:
                return False
        return self._memory is not None and not self._fallback

    async def publish(self, channel: str, message: str) -> None:
        if self._redis is not None:
            if _is_shell_output(channel):
                sid = channel[6:]
                await self._redis.eval(_SHELL_APPEND_TRIM, 4, f"shellbuf:{sid}", SHELL_DIRTY_KEY,
                                       SHELL_FRESH_KEY, f"shellpos:{sid}",
                                       message, SHELL_BUFFER_MAX, sid, _first_position(), channel)
            else:
                await self._redis.publish(channel, message)
        elif self._memory is not None:
            await self._memory.publish(channel, message)
        else:
            raise RuntimeError("bus not connected")

    async def publish_json(self, channel: str, obj: Any) -> None:
        await self.publish(channel, json.dumps(obj))

    async def get_shell_buffer(self, shell_id: str) -> str:
        if self._redis is not None:
            return (await self._redis.get(f"shellbuf:{shell_id}")) or ""
        elif self._memory is not None:
            return self._memory._shellbufs.get(shell_id, "")
        return ""

    async def shell_snapshot(self, shell_id: str) -> tuple[str, int | None]:
        if self._redis is not None:
            text, end = await self._redis.mget(f"shellbuf:{shell_id}", f"shellpos:{shell_id}")
        elif self._memory is not None:
            text = self._memory._shellbufs.get(shell_id)
            end = self._memory._shellpos.get(shell_id)
        else:
            text = end = None
        return text or "", int(end) if text and end is not None else None

    async def clear_shell_buffer(self, shell_id: str) -> None:
        if self._redis is not None:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.delete(f"shellbuf:{shell_id}", f"shellpos:{shell_id}")
                pipe.srem(SHELL_DIRTY_KEY, shell_id)
                pipe.srem(SHELL_FRESH_KEY, shell_id)
                await pipe.execute()
        elif self._memory is not None:
            self._memory._shellbufs.pop(shell_id, None)
            self._memory._shellpos.pop(shell_id, None)
            self._memory._dirty.discard(shell_id)
            self._memory._fresh.discard(shell_id)

    async def take_dirty_shells(self, limit: int) -> list[str]:
        """Remove and return up to `limit` shell ids whose buffer changed since they were last taken."""
        if self._redis is not None:
            return list(await self._redis.spop(SHELL_DIRTY_KEY, limit) or [])
        if self._memory is not None:
            return [self._memory._dirty.pop() for _ in range(min(limit, len(self._memory._dirty)))]
        return []

    async def mark_shells_dirty(self, shell_ids: list[str]) -> None:
        if not shell_ids:
            return
        if self._redis is not None:
            await self._redis.sadd(SHELL_DIRTY_KEY, *shell_ids)
        elif self._memory is not None:
            self._memory._dirty.update(shell_ids)

    async def mark_buffered_shells_dirty(self, batch: int = 500) -> int:
        """Mark every shell that has a live buffer as changed, so the next flush copies it."""
        if self._redis is not None:
            marked = 0
            pending: list[str] = []
            async for key in self._redis.scan_iter(match="shellbuf:*", count=batch):
                pending.append(key[len("shellbuf:"):])
                if len(pending) >= batch:
                    await self.mark_shells_dirty(pending)
                    marked += len(pending)
                    pending = []
            await self.mark_shells_dirty(pending)
            return marked + len(pending)
        if self._memory is not None:
            self._memory._dirty.update(self._memory._shellbufs)
            return len(self._memory._shellbufs)
        return 0

    async def shell_buffer_with_history(self, shell_id: str, stored: str) -> str:
        """The live buffer for a shell. When the live buffer was lost and restarted since the
        stored copy was written, the stored copy is put back in front of the new output first."""
        stored = trim_shell_buffer(stored)
        if self._redis is not None:
            return await self._redis.eval(_SHELL_WITH_HISTORY, 2, f"shellbuf:{shell_id}", SHELL_FRESH_KEY,
                                          stored, SHELL_BUFFER_MAX, shell_id) or ""
        if self._memory is not None:
            mem = self._memory
            if stored and shell_id in mem._fresh:
                mem._shellbufs[shell_id] = trim_shell_buffer(stored + mem._shellbufs.get(shell_id, ""))
            mem._fresh.discard(shell_id)
            return mem._shellbufs.get(shell_id, "")
        return ""

    async def subscribe(self, channel: str, ready: asyncio.Event | None = None) -> AsyncIterator[str]:
        shell_output = _is_shell_output(channel)
        async with aclosing(self._listen(channel, ready)) as messages:
            async for raw in messages:
                yield _unpack_chunk(raw)[0] if shell_output else raw

    async def subscribe_shell(
        self, shell_id: str, ready: asyncio.Event | None = None,
    ) -> AsyncIterator[tuple[str, int | None]]:
        async with aclosing(self._listen(shell_channel(shell_id), ready)) as messages:
            async for raw in messages:
                yield _unpack_chunk(raw)

    async def _listen(self, channel: str, ready: asyncio.Event | None) -> AsyncIterator[str]:
        if self._redis is not None:
            pubsub = self._redis.pubsub()
            await pubsub.subscribe(channel)
            try:
                async for msg in pubsub.listen():
                    if msg is None:
                        continue
                    if msg.get("type") == "subscribe" and ready is not None:
                        ready.set()
                    elif msg.get("type") == "message":
                        yield msg["data"]
            finally:
                try:
                    await pubsub.unsubscribe(channel)
                finally:
                    await pubsub.aclose()
        elif self._memory is not None:
            async for msg in self._memory.subscribe(channel, ready):
                yield msg
        else:
            raise RuntimeError("bus not connected")


bus = Bus(settings.redis_url)
