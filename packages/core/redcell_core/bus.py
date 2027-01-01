"""Redis pub/sub bus for live events. If Redis is unreachable at connect(), falls
back to an in-process pub/sub with an identical public API (single-node dev, tests).
In live mode connect() retries first, logs the fallback, reports ping() as down,
and keeps retrying Redis in the background until the shared bus is restored."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any

import redis.asyncio as redis

from .config import settings
from .logs import get_logger

_log = get_logger("bus")

_MIN_RECONNECT_DELAY = 0.01
_MAX_RECONNECT_DELAY = 30.0
_RECOVERY_TIMEOUT = 15.0
_MOVED_TTL_SECONDS = 24 * 60 * 60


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
local pos_set = redis.call('SET', KEYS[4], ARGV[4], 'NX')
if pos_set then
  redis.call('SET', KEYS[5], ARGV[6])
else
  redis.call('SET', KEYS[5], ARGV[6], 'NX')
end
local pos = string.format('%.0f', redis.call('INCRBY', KEYS[4], #ARGV[1]))
local stream = redis.call('GET', KEYS[5]) or ARGV[6]
redis.call('PUBLISH', ARGV[5], string.char(0) .. pos .. ':' .. stream .. string.char(0) .. ARGV[1])
return pos
"""

_SHELL_WITH_HISTORY = _UTF8_TRIM + """
local cur = redis.call('GET', KEYS[1]) or ''
local fresh = redis.call('SREM', KEYS[2], ARGV[3]) == 1
if ARGV[1] == '' or not fresh then return cur end
local buf = trim(ARGV[1] .. cur, tonumber(ARGV[2]))
redis.call('SET', KEYS[1], buf)
return buf
"""

_SHELL_MOVE = _UTF8_TRIM + """
local sid, pending = ARGV[1], ARGV[3]
local clears, sent = 0, 0
local seen = redis.call('HGET', KEYS[4], sid)
if seen then
  local c, n = string.match(seen, '(%d+):(%d+)')
  clears, sent = tonumber(c), tonumber(n)
end
if clears < tonumber(ARGV[5]) then
  redis.call('DEL', KEYS[1], KEYS[5], KEYS[6])
  redis.call('SREM', KEYS[2], sid)
  redis.call('SREM', KEYS[3], sid)
  sent = 0
end
local existed = redis.call('EXISTS', KEYS[1]) == 1
local fresh = not existed or redis.call('SISMEMBER', KEYS[3], sid) == 1
local buf = redis.call('GET', KEYS[1]) or ''
local unsent = math.min(tonumber(ARGV[4]) - sent, #pending)
if unsent > 0 then buf = buf .. string.sub(pending, #pending - unsent + 1) end
local redis_pos = tonumber(redis.call('GET', KEYS[5]))
local pos = math.max((redis_pos or 0) + math.max(unsent, 0), tonumber(ARGV[10]))
if pos > 0 then redis.call('SET', KEYS[5], string.format('%.0f', pos)) end
if redis_pos and unsent > 0 then
  redis.call('SET', KEYS[6], ARGV[12])
elseif not redis_pos and ARGV[11] ~= '' then
  redis.call('SET', KEYS[6], ARGV[11])
end
if fresh and ARGV[7] == '1' then
  buf = ARGV[6] .. buf
  redis.call('SREM', KEYS[3], sid)
elseif not existed and buf ~= '' then
  redis.call('SADD', KEYS[3], sid)
end
if buf ~= '' then redis.call('SET', KEYS[1], trim(buf, tonumber(ARGV[2]))) end
if ARGV[8] == '1' then redis.call('SADD', KEYS[2], sid) end
redis.call('HSET', KEYS[4], sid, ARGV[5] .. ':' .. ARGV[4])
redis.call('EXPIRE', KEYS[4], ARGV[9])
"""


def _is_shell_output(channel: str) -> bool:
    return channel.startswith("shell:")


def _new_stream_id() -> str:
    return uuid.uuid4().hex[:12]


def _first_position(floor: int = 0) -> int:
    return max(int(time.time() * (1 << 20)), floor + 1 if floor else 0)


def _pack_chunk(text: str, end: int, stream: str | None = None) -> str:
    header = f"{end}:{stream}" if stream else str(end)
    return f"\x00{header}\x00{text}"


def _unpack_chunk(raw: str) -> tuple[str, int | None, str | None]:
    if raw.startswith("\x00"):
        header, sep, text = raw[1:].partition("\x00")
        if sep:
            end_str, colon, stream = header.partition(":")
            if end_str.isdecimal() and (not colon or stream):
                return text, int(end_str), stream or None
    return raw, None, None


@dataclass
class _ShellLog:
    """What a shell did while the bus was in memory: the output itself, how many bytes there
    were in total, how often it was cleared, and the stored copy put in front of it, if any."""

    pending: str = ""
    total: int = 0
    clears: int = 0
    history: str | None = None


@dataclass(eq=False)
class _FallbackSub:
    channel: str
    pubsub: Any | None = None


async def _close_pubsub(pubsub: Any, channel: str, *, unsubscribe: bool = True) -> None:
    try:
        if unsubscribe:
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe(channel)
    finally:
        with contextlib.suppress(Exception):
            await pubsub.aclose()


def trim_shell_buffer(text: str, limit: int = SHELL_BUFFER_MAX) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    return encoded[-limit:].decode("utf-8", "ignore")


class _MemoryBackend:
    def __init__(self, last_pos: dict[str, int] | None = None) -> None:
        self._subs: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._shellbufs: dict[str, str] = {}
        self._shellpos: dict[str, int] = {}
        self._shellstreams: dict[str, str] = {}
        self._last_pos: dict[str, int] = last_pos if last_pos is not None else {}
        self._dirty: set[str] = set()
        self._fresh: set[str] = set()
        self._logs: dict[str, _ShellLog] = defaultdict(_ShellLog)
        self._move_id = uuid.uuid4().hex

    async def publish(self, channel: str, message: str) -> None:
        if _is_shell_output(channel):
            sid = channel[6:]
            if sid not in self._shellbufs:
                self._fresh.add(sid)
            self._shellbufs[sid] = trim_shell_buffer(self._shellbufs.get(sid, "") + message)
            self._dirty.add(sid)
            log = self._logs[sid]
            log.pending = trim_shell_buffer(log.pending + message)
            size = len(message.encode("utf-8"))
            log.total += size
            if sid not in self._shellpos:
                self._shellpos[sid] = _first_position(self._last_pos.get(sid, 0))
                self._shellstreams[sid] = _new_stream_id()
            end = self._shellpos[sid] + size
            self._shellpos[sid] = end
            self._last_pos[sid] = max(self._last_pos.get(sid, 0), end)
            message = _pack_chunk(message, end, self._shellstreams[sid])
        for q in list(self._subs.get(channel, ())):
            q.put_nowait(message)

    async def subscribe(
        self,
        channel: str,
        ready: asyncio.Event | None = None,
        stop: asyncio.Event | None = None,
    ) -> AsyncIterator[str]:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._subs[channel].add(q)
        if ready is not None:
            ready.set()
        try:
            if stop is None:
                while True:
                    yield await q.get()
            while not stop.is_set():
                get_task = asyncio.create_task(q.get())
                stop_task = asyncio.create_task(stop.wait())
                try:
                    done, pending = await asyncio.wait(
                        {get_task, stop_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                except BaseException:
                    get_task.cancel()
                    stop_task.cancel()
                    await asyncio.gather(get_task, stop_task, return_exceptions=True)
                    raise
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                if get_task in done:
                    yield get_task.result()
            while not q.empty():
                yield q.get_nowait()
        finally:
            self._subs[channel].discard(q)


class Bus:
    def __init__(self, url: str) -> None:
        self._url = url
        self._redis: redis.Redis | None = None
        self._memory: _MemoryBackend | None = None
        self._fallback = False
        self._closed = False
        self._retry_task: asyncio.Task[None] | None = None
        self._recovered: asyncio.Event | None = None
        self._fallback_subs: set[_FallbackSub] = set()
        self._moving: asyncio.Event | None = None
        self._last_shell_pos: dict[str, int] = {}

    async def _dial_redis(self) -> redis.Redis:
        client: redis.Redis | None = None
        try:
            client = redis.from_url(self._url, decode_responses=True)
            await client.ping()
            return client
        except BaseException:
            if client is not None:
                with contextlib.suppress(Exception):
                    await client.aclose()
            raise

    async def _stop_reconnect(self) -> None:
        retry_task, self._retry_task = self._retry_task, None
        if retry_task is not None and not retry_task.done():
            retry_task.cancel()
            await asyncio.gather(retry_task, return_exceptions=True)

    async def _subscribe_fallback_subs(
        self, client: redis.Redis, prepared: dict[_FallbackSub, Any]
    ) -> None:
        while True:
            missing = [sub for sub in self._fallback_subs if sub not in prepared]
            if not missing:
                return
            for sub in missing:
                if self._closed or not self._fallback:
                    return
                if sub not in self._fallback_subs:
                    continue
                ps = client.pubsub()
                try:
                    await ps.subscribe(sub.channel)
                except BaseException:
                    with contextlib.suppress(Exception):
                        await ps.aclose()
                    raise
                if self._closed or not self._fallback or sub not in self._fallback_subs:
                    await _close_pubsub(ps, sub.channel)
                    continue
                prepared[sub] = ps

    async def _cleanup_recovery(self, client: redis.Redis, prepared: dict[_FallbackSub, Any]) -> None:
        items = list(prepared.items())
        prepared.clear()
        try:
            for sub, ps in items:
                await _close_pubsub(ps, sub.channel)
        finally:
            with contextlib.suppress(Exception):
                await client.aclose()

    async def _shells_settled(self) -> None:
        while self._moving is not None:
            await self._moving.wait()

    async def _move_shell_output(self, client: redis.Redis, mem: _MemoryBackend) -> None:
        shell_ids = list(dict.fromkeys([*mem._logs, *mem._dirty]))
        if not shell_ids:
            return
        async with client.pipeline(transaction=True) as pipe:
            for sid in shell_ids:
                log = mem._logs.get(sid) or _ShellLog()
                pipe.eval(
                    _SHELL_MOVE,
                    6,
                    f"shellbuf:{sid}",
                    SHELL_DIRTY_KEY,
                    SHELL_FRESH_KEY,
                    f"shellmoved:{mem._move_id}",
                    f"shellpos:{sid}",
                    f"shellstream:{sid}",
                    sid,
                    SHELL_BUFFER_MAX,
                    log.pending,
                    log.total,
                    log.clears,
                    log.history or "",
                    "0" if log.history is None else "1",
                    "1" if sid in mem._dirty else "0",
                    _MOVED_TTL_SECONDS,
                    mem._shellpos.get(sid, 0),
                    mem._shellstreams.get(sid, ""),
                    _new_stream_id(),
                )
            await pipe.execute()

    def _switch_to_redis(
        self, client: redis.Redis, prepared: dict[_FallbackSub, Any]
    ) -> list[tuple[_FallbackSub, Any]]:
        stale: list[tuple[_FallbackSub, Any]] = []
        for sub, ps in prepared.items():
            if sub in self._fallback_subs:
                sub.pubsub = ps
            else:
                stale.append((sub, ps))
        prepared.clear()
        self._redis = client
        self._memory = None
        self._fallback = False
        self._retry_task = None
        if self._recovered is not None:
            self._recovered.set()
        return stale

    async def _reconnect_loop(self) -> None:
        delay = min(_MAX_RECONNECT_DELAY, max(settings.redis_connect_delay, _MIN_RECONNECT_DELAY))
        while not self._closed and self._fallback:
            await asyncio.sleep(delay)
            if self._closed or not self._fallback:
                return
            try:
                client = await self._dial_redis()
            except Exception as exc:
                delay = min(delay * 2, _MAX_RECONNECT_DELAY)
                _log.warning("redis still unavailable (%s); retrying in %.1fs", exc, delay)
                continue
            mem = self._memory
            if self._closed or not self._fallback or mem is None:
                with contextlib.suppress(Exception):
                    await client.aclose()
                return
            prepared: dict[_FallbackSub, Any] = {}
            try:
                try:
                    async with asyncio.timeout(_RECOVERY_TIMEOUT):
                        await self._subscribe_fallback_subs(client, prepared)
                        self._moving = asyncio.Event()
                        await self._move_shell_output(client, mem)
                        await self._subscribe_fallback_subs(client, prepared)
                    if self._closed or not self._fallback or self._memory is not mem:
                        await self._cleanup_recovery(client, prepared)
                        return
                    stale = self._switch_to_redis(client, prepared)
                finally:
                    moving, self._moving = self._moving, None
                    if moving is not None:
                        moving.set()
            except asyncio.CancelledError:
                await self._cleanup_recovery(client, prepared)
                raise
            except Exception as exc:
                await self._cleanup_recovery(client, prepared)
                delay = min(delay * 2, _MAX_RECONNECT_DELAY)
                _log.warning("redis recovery failed (%s); retrying in %.1fs", str(exc) or type(exc).__name__, delay)
                continue
            for sub, ps in stale:
                await _close_pubsub(ps, sub.channel)
            _log.info("redis connection restored; switched from the in-memory bus to redis")
            return

    async def connect(self) -> None:
        await self._stop_reconnect()
        old_client, self._redis = self._redis, None
        if old_client is not None:
            with contextlib.suppress(Exception):
                await old_client.aclose()
        old_recovered, self._recovered = self._recovered, asyncio.Event()
        if old_recovered is not None:
            old_recovered.set()
        self._closed = False
        live = settings.run_mode == "live"
        attempts = max(1, settings.redis_connect_attempts) if live else 1
        for attempt in range(1, attempts + 1):
            try:
                client = await self._dial_redis()
            except Exception as exc:
                if attempt < attempts:
                    _log.warning("redis unavailable (attempt %d/%d): %s", attempt, attempts, exc)
                    await asyncio.sleep(settings.redis_connect_delay)
                    continue
                if live:
                    _log.error(
                        "redis unavailable after %d attempts (%s): using the in-memory bus, "
                        "which is not shared with other processes; retrying in background",
                        attempts,
                        exc,
                    )
                self._memory = _MemoryBackend(self._last_shell_pos)
                self._fallback = live
                if live:
                    self._retry_task = asyncio.create_task(self._reconnect_loop())
                return
            self._redis = client
            self._memory = None
            self._fallback = False
            return

    async def close(self) -> None:
        self._closed = True
        await self._stop_reconnect()
        recovered, self._recovered = self._recovered, None
        client, self._redis, self._memory, self._fallback = self._redis, None, None, False
        subs, self._fallback_subs = list(self._fallback_subs), set()
        if recovered is not None:
            recovered.set()
        for sub in subs:
            ps, sub.pubsub = sub.pubsub, None
            if ps is not None:
                await _close_pubsub(ps, sub.channel)
        if client is not None:
            await client.aclose()

    @property
    def transport(self) -> str:
        return "redis" if self._redis is not None else "memory"

    @property
    def is_fallback(self) -> bool:
        return self._fallback

    @property
    def recovery_event(self) -> asyncio.Event | None:
        """Event set when the current live fallback switches back to Redis."""
        return self._recovered if self._fallback else None

    async def ping(self) -> bool:
        if self._redis is not None:
            try:
                return bool(await self._redis.ping())
            except Exception:
                return False
        return self._memory is not None and not self._fallback

    async def publish(self, channel: str, message: str) -> None:
        if _is_shell_output(channel):
            await self._shells_settled()
        if self._redis is not None:
            if _is_shell_output(channel):
                sid = channel[6:]
                pos = await self._redis.eval(
                    _SHELL_APPEND_TRIM,
                    5,
                    f"shellbuf:{sid}",
                    SHELL_DIRTY_KEY,
                    SHELL_FRESH_KEY,
                    f"shellpos:{sid}",
                    f"shellstream:{sid}",
                    message,
                    SHELL_BUFFER_MAX,
                    sid,
                    _first_position(self._last_shell_pos.get(sid, 0)),
                    channel,
                    _new_stream_id(),
                )
                if pos is not None:
                    self._last_shell_pos[sid] = max(self._last_shell_pos.get(sid, 0), int(pos))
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

    async def shell_snapshot(self, shell_id: str) -> tuple[str, int | None, str | None]:
        if self._redis is not None:
            text, end, stream = await self._redis.mget(
                f"shellbuf:{shell_id}", f"shellpos:{shell_id}", f"shellstream:{shell_id}"
            )
        elif self._memory is not None:
            text = self._memory._shellbufs.get(shell_id)
            end = self._memory._shellpos.get(shell_id)
            stream = self._memory._shellstreams.get(shell_id)
        else:
            text = end = stream = None
        if not text:
            return "", None, None
        return text, int(end) if end is not None else None, stream

    async def clear_shell_buffer(self, shell_id: str) -> None:
        await self._shells_settled()
        if self._redis is not None:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.delete(f"shellbuf:{shell_id}", f"shellpos:{shell_id}", f"shellstream:{shell_id}")
                pipe.srem(SHELL_DIRTY_KEY, shell_id)
                pipe.srem(SHELL_FRESH_KEY, shell_id)
                await pipe.execute()
        elif self._memory is not None:
            self._memory._shellbufs.pop(shell_id, None)
            self._memory._shellpos.pop(shell_id, None)
            self._memory._shellstreams.pop(shell_id, None)
            self._memory._dirty.discard(shell_id)
            self._memory._fresh.discard(shell_id)
            self._memory._logs[shell_id] = _ShellLog(clears=self._memory._logs[shell_id].clears + 1)

    async def take_dirty_shells(self, limit: int) -> list[str]:
        """Remove and return up to `limit` shell ids whose buffer changed since they were last taken."""
        await self._shells_settled()
        if self._redis is not None:
            return list(await self._redis.spop(SHELL_DIRTY_KEY, limit) or [])
        if self._memory is not None:
            return [self._memory._dirty.pop() for _ in range(min(limit, len(self._memory._dirty)))]
        return []

    async def mark_shells_dirty(self, shell_ids: list[str]) -> None:
        if not shell_ids:
            return
        await self._shells_settled()
        if self._redis is not None:
            await self._redis.sadd(SHELL_DIRTY_KEY, *shell_ids)
        elif self._memory is not None:
            self._memory._dirty.update(shell_ids)

    async def mark_buffered_shells_dirty(self, batch: int = 500) -> int:
        """Mark every shell that has a live buffer as changed, so the next flush copies it."""
        await self._shells_settled()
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
        await self._shells_settled()
        if self._redis is not None:
            return await self._redis.eval(_SHELL_WITH_HISTORY, 2, f"shellbuf:{shell_id}", SHELL_FRESH_KEY,
                                          stored, SHELL_BUFFER_MAX, shell_id) or ""
        if self._memory is not None:
            mem = self._memory
            if shell_id in mem._fresh:
                mem._logs[shell_id].history = stored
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
    ) -> AsyncIterator[tuple[str, int | None, str | None]]:
        async with aclosing(self._listen(shell_channel(shell_id), ready)) as messages:
            async for raw in messages:
                yield _unpack_chunk(raw)

    async def _listen(self, channel: str, ready: asyncio.Event | None) -> AsyncIterator[str]:
        if self._redis is None and self._memory is None:
            raise RuntimeError("bus not connected")
        pubsub: Any | None = None
        if self._memory is not None and self._fallback:
            sub = _FallbackSub(channel=channel)
            self._fallback_subs.add(sub)
            try:
                async for msg in self._memory.subscribe(channel, ready, stop=self._recovered):
                    yield msg
                pubsub, sub.pubsub = sub.pubsub, None
            finally:
                self._fallback_subs.discard(sub)
                dangling, sub.pubsub = sub.pubsub, None
                if dangling is not None:
                    await _close_pubsub(dangling, channel)
            if pubsub is None and self._redis is None:
                return
            ready = None
        if pubsub is not None or self._redis is not None:
            if pubsub is None:
                assert self._redis is not None
                pubsub = self._redis.pubsub()
                try:
                    await pubsub.subscribe(channel)
                except BaseException:
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()
                    raise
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
