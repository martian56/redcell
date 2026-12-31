"""The WebSocket relay says when its subscription is active and gives shell output positions."""

import asyncio
import json

import pytest
from app.routers import ws as ws_router
from fastapi import WebSocketDisconnect
from redcell_core.bus import Bus, chat_channel, shell_channel


class FakeSocket:
    def __init__(self) -> None:
        self.sent: asyncio.Queue[str | bytes] = asyncio.Queue()
        self.gone = asyncio.Event()

    async def send_text(self, text: str) -> None:
        self.sent.put_nowait(text)

    async def send_bytes(self, data: bytes) -> None:
        self.sent.put_nowait(data)

    async def receive_text(self) -> str:
        await self.gone.wait()
        raise WebSocketDisconnect()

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
