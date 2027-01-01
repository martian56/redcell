"""The WebSocket relay says when its subscription is active and gives shell output positions."""

import asyncio
import json

import pytest
from app.routers import ws as ws_router
from fastapi import WebSocketDisconnect
from redcell_core import bus as bus_module
from redcell_core.bus import Bus, chat_channel, shell_channel
from redcell_core.config import settings


class FakeSocket:
    def __init__(self) -> None:
        self.sent: asyncio.Queue[str | bytes] = asyncio.Queue()
        self.gone = asyncio.Event()
        self.closed_code: int | None = None

    async def send_text(self, text: str) -> None:
        self.sent.put_nowait(text)

    async def send_bytes(self, data: bytes) -> None:
        self.sent.put_nowait(data)

    async def receive_text(self) -> str:
        await self.gone.wait()
        raise WebSocketDisconnect()

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code
        self.gone.set()

    async def next(self) -> str | bytes:
        return await asyncio.wait_for(self.sent.get(), timeout=2)


@pytest.fixture
async def memory_bus(monkeypatch):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert bus.transport == "memory"
    monkeypatch.setattr(ws_router, "bus", bus)
    return bus


async def _subscribed(bus: Bus, channel: str) -> None:
    async with asyncio.timeout(2):
        while not bus._memory._subs.get(channel):
            await asyncio.sleep(0.005)


async def test_ready_frame_comes_after_the_subscription_and_before_messages(memory_bus):
    sock = FakeSocket()
    channel = chat_channel("run-1")
    pump = asyncio.create_task(ws_router._pump(sock, channel, True))
    assert await sock.next() == b'{"type":"subscribed"}'
    assert memory_bus._memory._subs[channel]
    await memory_bus.publish_json(channel, {"id": "msg-1"})
    assert json.loads(await sock.next()) == {"id": "msg-1"}
    sock.gone.set()
    await asyncio.wait_for(pump, timeout=2)
    assert not memory_bus._memory._subs[channel]


async def test_shell_frames_carry_the_snapshot_position(memory_bus):
    sock = FakeSocket()
    pump = asyncio.create_task(ws_router._pump_shell(sock, "sh-1", True))
    assert await sock.next() == ws_router.SUBSCRIBED_FRAME
    await memory_bus.publish(shell_channel("sh-1"), '{"a":1}\r\n')
    _, end, stream = await memory_bus.shell_snapshot("sh-1")
    assert json.loads(await sock.next()) == {"data": '{"a":1}\r\n', "end": end, "stream": stream}
    sock.gone.set()
    await asyncio.wait_for(pump, timeout=2)


async def test_clients_that_do_not_ask_get_plain_output_only(memory_bus):
    sock = FakeSocket()
    channel = shell_channel("sh-1")
    pump = asyncio.create_task(ws_router._pump_shell(sock, "sh-1"))
    await _subscribed(memory_bus, channel)
    await memory_bus.publish(channel, "id\r\n")
    assert await sock.next() == "id\r\n"
    sock.gone.set()
    await asyncio.wait_for(pump, timeout=2)
    assert sock.sent.empty()


async def test_fallback_socket_closes_on_redis_recovery_so_client_refetches(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False
    stopped = asyncio.Event()

    class FakePubSub:
        async def subscribe(self, channel: str) -> None:
            pass

        async def listen(self):
            await stopped.wait()
            if False:
                yield {}

        async def unsubscribe(self, channel: str) -> None:
            pass

        async def aclose(self) -> None:
            stopped.set()

    class FakeRedis:
        async def ping(self) -> bool:
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pubsub(self) -> FakePubSub:
            return FakePubSub()

        async def aclose(self) -> None:
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    real_bus = Bus("redis://127.0.0.1:1")
    monkeypatch.setattr(ws_router, "bus", real_bus)
    try:
        await real_bus.connect()
        assert real_bus.is_fallback
        assert real_bus.recovery_event is not None

        sock = FakeSocket()
        pump = asyncio.create_task(ws_router._pump(sock, chat_channel("run-1"), True))
        assert await sock.next() == ws_router.SUBSCRIBED_FRAME

        redis_up = True
        await asyncio.wait_for(pump, timeout=2)
        assert real_bus.transport == "redis"
        assert real_bus.recovery_event is None
        assert sock.closed_code == 1012
        assert not real_bus._fallback_subs
    finally:
        stopped.set()
        await real_bus.close()
