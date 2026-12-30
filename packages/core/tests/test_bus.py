import asyncio
import logging

import pytest
from redcell_core import bus as bus_module
from redcell_core.bus import (
    _SHELL_MOVE,
    SHELL_BUFFER_MAX,
    SHELL_DIRTY_KEY,
    SHELL_FRESH_KEY,
    Bus,
    control_channel,
    shell_channel,
    trim_shell_buffer,
)
from redcell_core.config import settings


@pytest.mark.asyncio
async def test_memory_pubsub_roundtrip():
    bus = Bus("redis://127.0.0.1:1")  # unreachable -> memory backend
    await bus.connect()
    assert bus.transport == "memory"
    got = []

    async def sub():
        async for m in bus.subscribe("t"):
            got.append(m)
            return

    task = asyncio.create_task(sub())
    await asyncio.sleep(0.05)
    await bus.publish("t", "hello")
    await asyncio.wait_for(task, timeout=2)
    assert got == ["hello"]


def test_control_channel():
    assert control_channel("run-1") == "control:run-1"


@pytest.fixture
def live_fast_retry(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 3)
    monkeypatch.setattr(settings, "redis_connect_delay", 0)


@pytest.mark.asyncio
async def test_live_fallback_is_logged_and_unhealthy(live_fast_retry, monkeypatch, caplog):
    monkeypatch.setattr(logging.getLogger("redcell"), "propagate", True)
    bus = Bus("redis://127.0.0.1:1")
    try:
        with caplog.at_level("WARNING", logger="redcell"):
            await bus.connect()
        assert bus.transport == "memory"
        assert bus.is_fallback
        assert not await bus.ping()
        assert any("in-memory" in r.getMessage() for r in caplog.records)
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_connect_retries_until_redis_answers(live_fast_retry, monkeypatch):
    calls = []

    class FakeRedis:
        async def ping(self):
            calls.append(1)
            if len(calls) < 3:
                raise ConnectionError("not yet")
            return True

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        assert len(calls) == 3
        assert bus.transport == "redis"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_reconnects_in_background_and_restores_health(monkeypatch, caplog):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 2)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)
    monkeypatch.setattr(logging.getLogger("redcell"), "propagate", True)

    attempts = 0
    published: list[tuple[str, str]] = []

    class FakeRedis:
        async def ping(self):
            nonlocal attempts
            attempts += 1
            if attempts < 4:
                raise ConnectionError("redis still booting")
            return True

        async def publish(self, channel: str, message: str):
            published.append((channel, message))

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        with caplog.at_level("INFO", logger="redcell"):
            await bus.connect()
            assert bus.transport == "memory"
            assert bus.is_fallback
            assert not await bus.ping()

            deadline = asyncio.get_running_loop().time() + 2.0
            while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.01)

        assert bus.transport == "redis"
        assert not bus.is_fallback
        assert await bus.ping()
        await bus.publish("control:run-1", "stop")
        assert published == [("control:run-1", "stop")]
        assert any("restored" in r.getMessage() for r in caplog.records)
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_subscriber_transitions_to_redis_on_recovery(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False
    redis_subscribed = asyncio.Event()
    redis_messages: asyncio.Queue[dict[str, str] | None] = asyncio.Queue()

    class FakePubSub:
        async def subscribe(self, channel: str):
            assert channel == "events:run-1"
            redis_subscribed.set()

        async def listen(self):
            while True:
                item = await redis_messages.get()
                if item is None:
                    return
                yield item

        async def unsubscribe(self, channel: str):
            pass

        async def aclose(self):
            pass

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pubsub(self):
            return FakePubSub()

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    got: list[str] = []
    ready = asyncio.Event()
    try:
        await bus.connect()
        assert bus.is_fallback

        async def reader():
            async for msg in bus.subscribe("events:run-1", ready=ready):
                got.append(msg)
                if len(got) == 2:
                    return

        task = asyncio.create_task(reader())
        await asyncio.wait_for(ready.wait(), timeout=2)
        await bus.publish("events:run-1", "from-memory")

        redis_up = True
        await asyncio.wait_for(redis_subscribed.wait(), timeout=2)
        await redis_messages.put({"type": "message", "data": "from-redis"})
        await asyncio.wait_for(task, timeout=2)
        assert got == ["from-memory", "from-redis"]
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_close_cancels_reconnect_and_wakes_subscribers(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    pings = 0
    closed = 0

    class FakeRedis:
        async def ping(self):
            nonlocal pings
            pings += 1
            raise ConnectionError("down")

        async def aclose(self):
            nonlocal closed
            closed += 1

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert bus.is_fallback

    ready = asyncio.Event()

    async def reader():
        async for _ in bus.subscribe("events:run-1", ready=ready):
            pass

    sub_task = asyncio.create_task(reader())
    await asyncio.wait_for(ready.wait(), timeout=2)
    await bus.close()
    await asyncio.wait_for(sub_task, timeout=2)

    pings_after_close = pings
    await asyncio.sleep(0.05)
    assert pings == pings_after_close
    assert closed == pings


@pytest.mark.asyncio
async def test_live_fallback_backoff_caps_and_closes_failed_clients(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 2.0)

    sleeps: list[float] = []
    closed = 0
    real_sleep = asyncio.sleep

    async def fake_sleep(delay: float):
        sleeps.append(delay)
        await real_sleep(0)

    class FakeRedis:
        async def ping(self):
            if len(sleeps) >= 6:
                return True
            raise ConnectionError("down")

        async def aclose(self):
            nonlocal closed
            closed += 1

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    monkeypatch.setattr(bus_module.asyncio, "sleep", fake_sleep)
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        deadline = asyncio.get_running_loop().time() + 2.0
        while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await real_sleep(0.005)
        assert bus.transport == "redis"
        assert sleeps == [2.0, 4.0, 8.0, 16.0, 30.0, 30.0]
        assert closed == 6
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_initial_reconnect_delay_is_capped(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 60.0)

    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(delay: float):
        sleeps.append(delay)
        await real_sleep(0)

    class FakeRedis:
        async def ping(self):
            if len(sleeps) >= 2:
                return True
            raise ConnectionError("down")

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    monkeypatch.setattr(bus_module.asyncio, "sleep", fake_sleep)
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        deadline = asyncio.get_running_loop().time() + 2.0
        while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await real_sleep(0.005)
        assert bus.transport == "redis"
        assert sleeps == [30.0, 30.0]
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_paused_consumer_receives_message_right_after_recovery(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False
    channels: dict[str, list[asyncio.Queue[dict[str, str]]]] = {}
    subscribe_calls = 0

    class FakePubSub:
        def __init__(self):
            self.channel: str | None = None
            self.queue: asyncio.Queue[dict[str, str]] = asyncio.Queue()

        async def subscribe(self, channel: str):
            nonlocal subscribe_calls
            subscribe_calls += 1
            self.channel = channel
            channels.setdefault(channel, []).append(self.queue)

        async def listen(self):
            while True:
                yield await self.queue.get()

        async def unsubscribe(self, channel: str):
            if channel in channels and self.queue in channels[channel]:
                channels[channel].remove(self.queue)

        async def aclose(self):
            pass

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pubsub(self):
            return FakePubSub()

        async def publish(self, channel: str, message: str):
            for queue in list(channels.get(channel, ())):
                queue.put_nowait({"type": "message", "data": message})

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    got: list[str] = []
    ready = asyncio.Event()
    paused = asyncio.Event()
    resume = asyncio.Event()
    try:
        await bus.connect()

        async def reader():
            async for msg in bus.subscribe("events:run-1", ready=ready):
                got.append(msg)
                if len(got) == 1:
                    paused.set()
                    await resume.wait()
                elif len(got) == 2:
                    return

        task = asyncio.create_task(reader())
        await asyncio.wait_for(ready.wait(), timeout=2)
        await bus.publish("events:run-1", "from-memory")
        await asyncio.wait_for(paused.wait(), timeout=2)

        redis_up = True
        deadline = asyncio.get_running_loop().time() + 2.0
        while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.005)
        assert bus.transport == "redis"
        assert subscribe_calls == 1

        # Publish while the recovered consumer is still paused before advancing its iterator.
        await bus.publish("events:run-1", "right-after-recovery")
        resume.set()
        await asyncio.wait_for(task, timeout=2)
        assert got == ["from-memory", "right-after-recovery"]
        assert subscribe_calls == 1
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_transfers_shell_buffers_and_retries_on_failure(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False
    fail_transfer = True
    transfer_attempts = 0
    closed_clients = 0
    closed_pubsubs = 0
    kv: dict[str, bytes] = {
        "shellbuf:sh-existing": b"before-",
        "shellbuf:sh-overflow": "é".encode() + b"a" * (SHELL_BUFFER_MAX - 2),
    }
    sets: dict[str, set[str]] = {SHELL_DIRTY_KEY: set(), SHELL_FRESH_KEY: set()}
    positions: dict[str, int] = {}
    streams: dict[str, str] = {}

    def _trim_bytes(data: bytes, limit: int) -> bytes:
        if len(data) <= limit:
            return data
        return data[-limit:].decode("utf-8", "ignore").encode("utf-8")

    class FakePipeline:
        def __init__(self):
            self.commands: list[tuple] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        def eval(self, *args):
            self.commands.append(args)

        async def execute(self):
            nonlocal transfer_attempts
            transfer_attempts += 1
            if fail_transfer:
                raise ConnectionError("boom during transfer")
            for script, numkeys, *rest in self.commands:
                assert script == _SHELL_MOVE
                buf_key, dirty_key, fresh_key, _, pos_key, stream_key = rest[:numkeys]
                sid, limit, pending, _, _, history, merged, dirty, _, position, stream, _ = rest[numkeys:]
                positions[pos_key] = position
                if stream:
                    streams[stream_key] = stream
                existed = buf_key in kv
                buf = kv.get(buf_key, b"") + pending.encode("utf-8")
                if merged == "1" and not existed:
                    buf = history.encode("utf-8") + buf
                elif not existed and buf:
                    sets[fresh_key].add(sid)
                if buf:
                    kv[buf_key] = _trim_bytes(buf, limit)
                if dirty == "1":
                    sets[dirty_key].add(sid)

    class FakePubSub:
        async def subscribe(self, channel: str):
            pass

        async def listen(self):
            await asyncio.Event().wait()
            if False:
                yield {}

        async def unsubscribe(self, channel: str):
            pass

        async def aclose(self):
            nonlocal closed_pubsubs
            closed_pubsubs += 1

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pubsub(self):
            return FakePubSub()

        def pipeline(self, transaction: bool = True):
            assert transaction
            return FakePipeline()

        async def aclose(self):
            nonlocal closed_clients
            closed_clients += 1

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    ready = asyncio.Event()

    async def reader():
        async for _ in bus.subscribe("events:run-1", ready=ready):
            pass

    sub_task: asyncio.Task[None] | None = None
    try:
        await bus.connect()
        sub_task = asyncio.create_task(reader())
        await asyncio.wait_for(ready.wait(), timeout=2)

        await bus.publish("shell:sh-clean", "already-flushed")
        assert await bus.take_dirty_shells(10) == ["sh-clean"]
        await bus.publish("shell:sh-new", "out")
        await bus.publish("shell:sh-existing", "after")
        await bus.publish("shell:sh-overflow", "Z")
        await bus.publish("shell:sh-merged", "old-")
        assert await bus.shell_buffer_with_history("sh-merged", "db-") == "db-old-"
        await bus.publish("shell:sh-merged", "new")
        await bus.mark_shells_dirty(["sh-empty-dirty"])

        redis_up = True
        deadline = asyncio.get_running_loop().time() + 2.0
        while (
            (transfer_attempts < 1 or closed_pubsubs < 1 or closed_clients < 2)
            and asyncio.get_running_loop().time() < deadline
        ):
            await asyncio.sleep(0.005)
        assert transfer_attempts >= 1
        assert bus.is_fallback
        assert bus._memory is not None
        text, position, stream = await bus.shell_snapshot("sh-new")
        assert text == "out"
        assert stream
        assert closed_pubsubs >= 1
        assert closed_clients >= 2

        fail_transfer = False
        deadline = asyncio.get_running_loop().time() + 2.0
        while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.005)
        assert bus.transport == "redis"

        assert kv["shellbuf:sh-new"] == b"out"
        assert positions["shellpos:sh-new"] == position
        assert positions["shellpos:sh-empty-dirty"] == 0
        assert "sh-new" in sets[SHELL_DIRTY_KEY]
        assert "sh-new" in sets[SHELL_FRESH_KEY]

        assert kv["shellbuf:sh-existing"] == b"before-after"
        assert "sh-existing" in sets[SHELL_DIRTY_KEY]
        assert "sh-existing" not in sets[SHELL_FRESH_KEY]

        overflow = kv["shellbuf:sh-overflow"]
        assert len(overflow) == SHELL_BUFFER_MAX - 1
        overflow_text = overflow.decode("utf-8")
        assert overflow_text == trim_shell_buffer("é" + "a" * (SHELL_BUFFER_MAX - 2) + "Z")

        assert kv["shellbuf:sh-merged"] == b"db-old-new"
        assert "sh-merged" in sets[SHELL_DIRTY_KEY]
        assert "sh-merged" not in sets[SHELL_FRESH_KEY]

        assert kv["shellbuf:sh-clean"] == b"already-flushed"
        assert "sh-clean" not in sets[SHELL_DIRTY_KEY]
        assert "sh-clean" in sets[SHELL_FRESH_KEY]

        assert "shellbuf:sh-empty-dirty" not in kv
        assert "sh-empty-dirty" in sets[SHELL_DIRTY_KEY]
        assert "sh-empty-dirty" not in sets[SHELL_FRESH_KEY]
    finally:
        if sub_task is not None:
            sub_task.cancel()
            await asyncio.gather(sub_task, return_exceptions=True)
        await bus.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("hang", [False, True])
async def test_shell_output_waits_for_a_running_move(monkeypatch, hang):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)
    if hang:
        monkeypatch.setattr(bus_module, "_RECOVERY_TIMEOUT", 0.05)

    redis_up = False
    moving = asyncio.Event()
    finish = asyncio.Event()
    appended: list[str] = []

    class FakePipeline:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        def eval(self, *_args):
            pass

        async def execute(self):
            nonlocal redis_up
            redis_up = not hang
            moving.set()
            await finish.wait()

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pipeline(self, transaction: bool = True):
            return FakePipeline()

        async def eval(self, _script, numkeys, *args):
            appended.append(args[numkeys])

        async def publish(self, channel: str, message: str):
            pass

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        await bus.publish("shell:sh", "A")
        redis_up = True
        await asyncio.wait_for(moving.wait(), timeout=2)
        late = asyncio.create_task(bus.publish("shell:sh", "B"))
        await asyncio.sleep(0.01)
        assert not late.done()
        if not hang:
            finish.set()
        await asyncio.wait_for(late, timeout=2)
        if hang:
            assert bus.is_fallback
            assert await bus.get_shell_buffer("sh") == "AB"
        else:
            assert bus.transport == "redis"
            assert appended == ["B"]
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_live_fallback_failed_redis_subscribe_closes_pubsubs_and_retries(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(settings, "redis_connect_attempts", 1)
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    redis_up = False
    fail_second_sub = True
    sub_attempts = 0
    closed_pubsubs = 0
    unsubscribed = 0
    sleep_calls = 0
    allow_retry = asyncio.Event()
    real_sleep = asyncio.sleep
    channels: dict[str, list[asyncio.Queue[dict[str, str]]]] = {}

    async def gated_sleep(delay: float):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls == 2:
            await allow_retry.wait()
        await real_sleep(delay)

    class FakePubSub:
        def __init__(self):
            self.channel: str | None = None
            self.queue: asyncio.Queue[dict[str, str]] = asyncio.Queue()

        async def subscribe(self, channel: str):
            nonlocal sub_attempts
            sub_attempts += 1
            if fail_second_sub and sub_attempts == 2:
                raise RuntimeError("subscribe failed")
            self.channel = channel
            channels.setdefault(channel, []).append(self.queue)

        async def listen(self):
            while True:
                yield await self.queue.get()

        async def unsubscribe(self, channel: str):
            nonlocal unsubscribed
            unsubscribed += 1
            if channel in channels and self.queue in channels[channel]:
                channels[channel].remove(self.queue)

        async def aclose(self):
            nonlocal closed_pubsubs
            closed_pubsubs += 1

    class FakeRedis:
        async def ping(self):
            if not redis_up:
                raise ConnectionError("down")
            return True

        def pubsub(self):
            return FakePubSub()

        async def publish(self, channel: str, message: str):
            for queue in list(channels.get(channel, ())):
                queue.put_nowait({"type": "message", "data": message})

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    monkeypatch.setattr(bus_module.asyncio, "sleep", gated_sleep)
    bus = Bus("redis://127.0.0.1:1")
    got_1: list[str] = []
    got_2: list[str] = []
    ready_1 = asyncio.Event()
    ready_2 = asyncio.Event()
    try:
        await bus.connect()

        async def reader(channel: str, ready: asyncio.Event, sink: list[str]):
            async for msg in bus.subscribe(channel, ready=ready):
                sink.append(msg)
                if len(sink) == 3:
                    return

        task_1 = asyncio.create_task(reader("events:run-1", ready_1, got_1))
        task_2 = asyncio.create_task(reader("events:run-2", ready_2, got_2))
        await asyncio.wait_for(asyncio.gather(ready_1.wait(), ready_2.wait()), timeout=2)

        await bus.publish("events:run-1", "first-memory")
        await bus.publish("events:run-2", "first-memory")

        redis_up = True
        deadline = asyncio.get_running_loop().time() + 2.0
        while closed_pubsubs < 2 and asyncio.get_running_loop().time() < deadline:
            await real_sleep(0.005)
        assert sub_attempts == 2
        assert closed_pubsubs == 2
        assert unsubscribed == 1
        assert bus.is_fallback
        assert not task_1.done()
        assert not task_2.done()

        await bus.publish("events:run-1", "still-in-memory")
        await bus.publish("events:run-2", "still-in-memory")

        fail_second_sub = False
        allow_retry.set()
        deadline = asyncio.get_running_loop().time() + 2.0
        while bus.transport != "redis" and asyncio.get_running_loop().time() < deadline:
            await real_sleep(0.005)
        assert bus.transport == "redis"

        await bus.publish("events:run-1", "after-recovery")
        await bus.publish("events:run-2", "after-recovery")
        await asyncio.wait_for(asyncio.gather(task_1, task_2), timeout=2)
        assert got_1 == ["first-memory", "still-in-memory", "after-recovery"]
        assert got_2 == ["first-memory", "still-in-memory", "after-recovery"]
    finally:
        allow_retry.set()
        await bus.close()


@pytest.mark.asyncio
async def test_redis_subscribe_failure_closes_pubsub(monkeypatch):
    closed = 0

    class FakePubSub:
        async def subscribe(self, channel: str):
            raise RuntimeError("subscribe boom")

        async def aclose(self):
            nonlocal closed
            closed += 1

    class FakeRedis:
        async def ping(self):
            return True

        def pubsub(self):
            return FakePubSub()

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        assert bus.transport == "redis"
        with pytest.raises(RuntimeError, match="subscribe boom"):
            async for _ in bus.subscribe("events:run-1"):
                pass
        assert closed == 1
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_sim_mode_does_not_start_background_reconnect(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(settings, "redis_connect_delay", 0.01)

    pings = 0

    class FakeRedis:
        async def ping(self):
            nonlocal pings
            pings += 1
            raise ConnectionError("down")

        async def aclose(self):
            pass

    monkeypatch.setattr(bus_module.redis, "from_url", lambda *a, **k: FakeRedis())
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        await asyncio.sleep(0.05)
        assert pings == 1
        assert bus.transport == "memory"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_invalid_redis_url_in_sim_mode_falls_back_without_raising(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    bus = Bus("foo://x")
    try:
        await bus.connect()
        assert bus.transport == "memory"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_sim_mode_memory_bus_is_healthy(monkeypatch):
    monkeypatch.setattr(settings, "run_mode", "sim")
    bus = Bus("redis://127.0.0.1:1")
    try:
        await bus.connect()
        assert bus.transport == "memory"
        assert not bus.is_fallback
        assert await bus.ping()
    finally:
        await bus.close()


async def _next(stream):
    return await asyncio.wait_for(anext(stream), timeout=2)


@pytest.mark.asyncio
async def test_shell_chunks_carry_the_position_the_snapshot_ends_at():
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    assert await bus.shell_snapshot("sh-1") == ("", None, None)
    ready = asyncio.Event()
    stream = bus.subscribe_shell("sh-1", ready)
    first = asyncio.create_task(_next(stream))
    await asyncio.wait_for(ready.wait(), timeout=2)

    await bus.publish(shell_channel("sh-1"), "one\n")
    text, start, stream_id = await first
    assert text == "one\n"
    assert stream_id is not None
    assert await bus.shell_snapshot("sh-1") == ("one\n", start, stream_id)

    await bus.publish(shell_channel("sh-1"), "one\n")
    await bus.publish(shell_channel("sh-1"), "\u00e9")
    assert await _next(stream) == ("one\n", start + 4, stream_id)
    assert await _next(stream) == ("\u00e9", start + 6, stream_id)
    assert await bus.shell_snapshot("sh-1") == ("one\none\n\u00e9", start + 6, stream_id)
    await stream.aclose()


@pytest.mark.asyncio
async def test_plain_subscribers_get_shell_output_without_positions():
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    ready = asyncio.Event()
    stream = bus.subscribe(shell_channel("sh-1"), ready)
    first = asyncio.create_task(_next(stream))
    await asyncio.wait_for(ready.wait(), timeout=2)
    await bus.publish(shell_channel("sh-1"), "id\r\n")
    assert await first == "id\r\n"
    await stream.aclose()


@pytest.mark.asyncio
async def test_a_lost_position_counter_restarts_above_the_old_one(monkeypatch):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    monkeypatch.setattr(bus_module.time, "time", lambda: 1000)
    await bus.publish(shell_channel("sh-1"), "before")
    _, before, first_stream = await bus.shell_snapshot("sh-1")
    await bus.clear_shell_buffer("sh-1")
    monkeypatch.setattr(bus_module.time, "time", lambda: 1000.001)
    await bus.publish(shell_channel("sh-1"), "after")
    _, after, second_stream = await bus.shell_snapshot("sh-1")
    assert after - len("after") > before
    assert second_stream != first_stream


@pytest.mark.asyncio
async def test_position_never_goes_backwards_when_clock_steps_back_or_after_burst(monkeypatch):
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    ready = asyncio.Event()
    sub = bus.subscribe_shell("sh-1", ready)
    first = asyncio.create_task(_next(sub))
    await asyncio.wait_for(ready.wait(), timeout=2)

    monkeypatch.setattr(bus_module.time, "time", lambda: 1000.0)
    await bus.publish(shell_channel("sh-1"), "before-")
    _, before, s1 = await first

    await bus.clear_shell_buffer("sh-1")
    monkeypatch.setattr(bus_module.time, "time", lambda: 900.0)
    await bus.publish(shell_channel("sh-1"), "x" * 2_000_000)
    chunk_text, burst_end, s2 = await _next(sub)
    assert len(chunk_text) == 2_000_000
    assert s2 != s1
    assert burst_end - len(chunk_text) > before

    await bus.clear_shell_buffer("sh-1")
    monkeypatch.setattr(bus_module.time, "time", lambda: 900.1)
    await bus.publish(shell_channel("sh-1"), "after")
    _, after, s3 = await _next(sub)
    assert s3 != s2
    assert after - len("after") > burst_end
    await sub.aclose()


@pytest.mark.parametrize("raw", ["plain", "", "\x00", "\x00x\x00text", "\x0012", "\x0012:\x00text"])
def test_output_without_a_position_is_passed_through(raw):
    assert bus_module._unpack_chunk(raw) == (raw, None, None)


def test_unpack_chunk_supports_position_with_and_without_stream():
    assert bus_module._unpack_chunk("\x0042\x00hi") == ("hi", 42, None)
    assert bus_module._unpack_chunk("\x0042:s1\x00hi") == ("hi", 42, "s1")


@pytest.mark.asyncio
async def test_redis_subscription_is_ready_only_once_redis_confirms_it():
    confirm = asyncio.Event()

    class FakePubSub:
        async def subscribe(self, channel):
            pass

        async def listen(self):
            await confirm.wait()
            yield {"type": "subscribe", "data": 1}
            yield {"type": "message", "data": "hello"}

        async def unsubscribe(self, channel):
            pass

        async def aclose(self):
            pass

    class FakeRedis:
        def pubsub(self):
            return FakePubSub()

    bus = Bus("redis://unused")
    bus._redis = FakeRedis()
    ready = asyncio.Event()
    stream = bus.subscribe("t", ready)
    first = asyncio.create_task(_next(stream))
    await asyncio.sleep(0.01)
    assert not ready.is_set()
    confirm.set()
    assert await first == "hello"
    assert ready.is_set()
    await stream.aclose()
