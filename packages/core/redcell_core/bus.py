"""Redis pub/sub bus for live events. If Redis is unreachable at connect(), falls
back to an in-process pub/sub with an identical public API (single-node dev, tests)."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

import redis.asyncio as redis

from .config import settings


def events_channel(run_id: str) -> str:
    return f"events:{run_id}"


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


def browser_channel(session_id: str) -> str:
    """Browser control-owner handoff (operator take/release) from the API to the worker."""
    return f"browser:{session_id}"


def interception_channel(event_id: str) -> str:
    return f"interception:{event_id}"


SHELL_BUFFER_MAX = 64 * 1024

_SHELL_APPEND_TRIM = """
redis.call('APPEND', KEYS[1], ARGV[1])
local len = redis.call('STRLEN', KEYS[1])
local max = tonumber(ARGV[2])
if len > max then
  local buf = redis.call('GETRANGE', KEYS[1], len - max, -1)
  local i = 1
  while i <= #buf do
    local b = string.byte(buf, i)
    if b < 128 or b >= 192 then break end
    i = i + 1
  end
  if i > 1 then buf = string.sub(buf, i) end
  redis.call('SET', KEYS[1], buf)
end
"""


class _MemoryBackend:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._shellbufs: dict[str, str] = {}

    async def publish(self, channel: str, message: str) -> None:
        if channel.startswith("shell:") and not channel.startswith("shellin:"):
            sid = channel[6:]
            buf = self._shellbufs.get(sid, "") + message
            encoded = buf.encode("utf-8")
            if len(encoded) > SHELL_BUFFER_MAX:
                buf = encoded[-SHELL_BUFFER_MAX:].decode("utf-8", "ignore")
            self._shellbufs[sid] = buf
        for q in list(self._subs.get(channel, ())):
            q.put_nowait(message)

    async def subscribe(self, channel: str) -> AsyncIterator[str]:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._subs[channel].add(q)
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

    async def connect(self) -> None:
        try:
            client = redis.from_url(self._url, decode_responses=True)
            await client.ping()
            self._redis = client
        except Exception:
            self._memory = _MemoryBackend()

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()

    @property
    def transport(self) -> str:
        return "redis" if self._redis is not None else "memory"

    async def ping(self) -> bool:
        if self._redis is not None:
            try:
                return bool(await self._redis.ping())
            except Exception:
                return False
        return self._memory is not None

    async def publish(self, channel: str, message: str) -> None:
        if self._redis is not None:
            if channel.startswith("shell:") and not channel.startswith("shellin:"):
                key = f"shellbuf:{channel[6:]}"
                await self._redis.eval(_SHELL_APPEND_TRIM, 1, key, message, SHELL_BUFFER_MAX)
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

    async def clear_shell_buffer(self, shell_id: str) -> None:
        if self._redis is not None:
            await self._redis.delete(f"shellbuf:{shell_id}")
        elif self._memory is not None:
            self._memory._shellbufs.pop(shell_id, None)

    async def subscribe(self, channel: str) -> AsyncIterator[str]:
        if self._redis is not None:
            pubsub = self._redis.pubsub()
            await pubsub.subscribe(channel)
            try:
                async for msg in pubsub.listen():
                    if msg is not None and msg.get("type") == "message":
                        yield msg["data"]
            finally:
                try:
                    await pubsub.unsubscribe(channel)
                finally:
                    await pubsub.aclose()
        elif self._memory is not None:
            async for msg in self._memory.subscribe(channel):
                yield msg
        else:
            raise RuntimeError("bus not connected")


bus = Bus(settings.redis_url)
