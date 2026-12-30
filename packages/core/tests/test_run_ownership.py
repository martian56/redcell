from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.routers import resources
from redcell_core import liveness, steer
from redcell_core.config import settings
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.run import control as control_mod
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import runs as runs_repo
from worker import tasks


class _FakeRedis:
    def __init__(self) -> None:
        self.keys: dict[str, str] = {}
        self.queue: dict[str, SimpleNamespace] = {}
        self.enqueued: list[tuple[str, tuple, dict]] = []
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise ConnectionError("redis is down")

    async def exists(self, key: str) -> int:
        self._check()
        return int(key in self.keys)

    async def get(self, key: str) -> str | None:
        self._check()
        return self.keys.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        self._check()
        if nx and key in self.keys:
            return None
        self.keys[key] = value
        return True

    async def getdel(self, key: str) -> str | None:
        self._check()
        return self.keys.pop(key, None)

    async def delete(self, *keys: str) -> None:
        self._check()
        for key in keys:
            self.keys.pop(key, None)

    async def zrange(self, name: str, start: int, end: int) -> list[bytes]:
        self._check()
        return [job_id.encode() for job_id in self.queue]

    async def enqueue_job(self, function: str, *args, _job_id: str | None = None, **kwargs):
        self._check()
        job_id = _job_id or f"job-{len(self.enqueued)}"
        self.enqueued.append((function, args, kwargs))
        self.queue[job_id] = SimpleNamespace(function=function, args=args)
        return job_id

    async def eval(self, script: str, numkeys: int, *args) -> int:
        self._check()
        if script == liveness._MARK_RESTART:
            owner_key, restart_key = args[0], args[1]
            cur = self.keys.get(owner_key)
            if cur is not None:
                self.keys[restart_key] = cur
                return 1
            return 0
        key, token = args[0], args[numkeys]
        holder = self.keys.get(key)
        if script == liveness._HOLD_OWNER:
            if holder not in (None, token):
                return 0
            self.keys[key] = token
            return 1
        if script == liveness._RELEASE_OWNER:
            if holder != token:
                return 0
            del self.keys[key]
            return 1
        if script == liveness._TAKE_RESTART:
            if holder != token:
                return 0
            del self.keys[key]
            return 1
        if script == liveness._CLEAR_STALE_RESTART:
            if holder is not None and holder != token:
                del self.keys[key]
                return 1
            return 0
        raise AssertionError(f"unexpected lua script: {script}")


class _SleepBackend:
    def __init__(self) -> None:
        self.cancelled = False
        self.closed = False

    async def run(self, command: str, on_output=None) -> ExecResult:
        try:
            await asyncio.sleep(30)
            return ExecResult(exit_code=0, output="done")
        except asyncio.CancelledError:
            self.cancelled = True
            raise

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_redis(monkeypatch):
    client = _FakeRedis()

    class _FakeJob:
        def __init__(self, job_id: str, r) -> None:
            self.job_id = job_id

        async def info(self):
            return client.queue.get(self.job_id)

    monkeypatch.setattr(liveness, "_r", client)
    monkeypatch.setattr(liveness, "Job", _FakeJob)
    monkeypatch.setattr(liveness, "_here", set())
    if hasattr(liveness, "_owned"):
        monkeypatch.setattr(liveness, "_owned", {})
    monkeypatch.setattr(liveness, "LEASE_TTL", 0.3, raising=False)
    monkeypatch.setattr(liveness, "LEASE_RENEW", 0.02, raising=False)
    monkeypatch.setattr(liveness, "LEASE_MARGIN", 0.1, raising=False)
    monkeypatch.setattr(liveness, "REDIS_RETRY", 0.01, raising=False)
    monkeypatch.setattr(liveness, "REDIS_ANSWER", 0.5, raising=False)
    monkeypatch.setattr(liveness, "TAKEOVER_AFTER", 0.35)
    monkeypatch.setattr(steer, "REDIS_RETRY", 0.01)
    monkeypatch.setattr(steer, "REDIS_ANSWER", 0.5)
    return client


async def test_only_one_owner_can_hold_a_run_lease(fake_redis):
    async with liveness.owning("run-1", fake_redis) as first:
        assert first is not None
        assert await liveness.has_owner("run-1", fake_redis)
        async with liveness.owning("run-1", fake_redis) as second:
            assert second is None
    assert not await liveness.has_owner("run-1", fake_redis)
    assert "run-owner:run-1" not in fake_redis.keys
    async with liveness.owning("run-1", fake_redis) as third:
        assert third is not None


async def test_clean_cancellation_releases_ownership_immediately(fake_redis):
    entered = asyncio.Event()

    async def worker():
        async with liveness.owning("run-cancel", fake_redis) as lease:
            assert lease is not None
            entered.set()
            await asyncio.sleep(30)

    task = asyncio.create_task(worker())
    await asyncio.wait_for(entered.wait(), timeout=2)
    assert "run-owner:run-cancel" in fake_redis.keys
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert "run-owner:run-cancel" not in fake_redis.keys
    assert not await liveness.has_owner("run-cancel", fake_redis)


async def test_renewals_keep_ownership_alive_past_lease_ttl(fake_redis):
    async with liveness.owning("run-renew", fake_redis) as lease:
        assert lease is not None
        await asyncio.sleep(0.45)
        assert not lease.lost
    assert "run-owner:run-renew" not in fake_redis.keys


async def test_owner_stops_when_another_worker_takes_the_lease(fake_redis):
    finished = []
    seen_lost = []

    with pytest.raises(liveness.RunOwnershipLost):
        async with liveness.owning("run-stolen", fake_redis) as lease:
            assert lease is not None
            fake_redis.keys["run-owner:run-stolen"] = "other-worker"
            try:
                await asyncio.sleep(2)
                finished.append(True)
            except asyncio.CancelledError:
                seen_lost.append(lease.lost)
                raise

    assert finished == []
    assert seen_lost == [True]
    assert fake_redis.keys["run-owner:run-stolen"] == "other-worker"


async def test_owner_stops_before_lease_expires_when_redis_is_unreachable(fake_redis):
    seen_lost = []

    with pytest.raises(liveness.RunOwnershipLost):
        async with liveness.owning("run-down", fake_redis) as lease:
            assert lease is not None
            fake_redis.down = True
            try:
                await asyncio.sleep(2)
            except asyncio.CancelledError:
                seen_lost.append(lease.lost)
                raise

    assert seen_lost == [True]


async def test_takeover_succeeds_after_crashed_owner_lease_expires(fake_redis):
    fake_redis.keys["run-owner:run-crash"] = "dead-worker"
    async with liveness.owning("run-crash", fake_redis) as blocked:
        assert blocked is None
    del fake_redis.keys["run-owner:run-crash"]
    async with liveness.owning("run-crash", fake_redis) as replacement:
        assert replacement is not None
        assert fake_redis.keys["run-owner:run-crash"] == replacement.token


async def test_duplicate_run_engagement_job_skips_when_live_owner_exists(fake_redis, monkeypatch):
    entered = asyncio.Event()
    release = asyncio.Event()
    claims = []
    compacts = []

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_claim(s, run_id):
        claims.append(run_id)
        return True

    async def fake_run_one(self, run_id):
        entered.set()
        await release.wait()

    async def fake_compact(ctx, run_id):
        compacts.append(run_id)

    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "claim", fake_claim)
    monkeypatch.setattr(tasks.Simulator, "run_one", fake_run_one)
    monkeypatch.setattr(tasks, "compact_run", fake_compact)

    first = asyncio.create_task(tasks.run_engagement({"redis": fake_redis}, "run-dup"))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        await asyncio.wait_for(tasks.run_engagement({"redis": fake_redis}, "run-dup"), timeout=0.5)
        assert claims == ["run-dup"]
        assert compacts == []

        release.set()
        await asyncio.wait_for(first, timeout=2)
    finally:
        release.set()
        if not first.done():
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
    assert claims == ["run-dup"]
    assert compacts == ["run-dup"]


async def test_resume_running_asks_for_every_running_run_again(fake_redis, monkeypatch):
    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_list_by_status(s, status):
        return [
            SimpleNamespace(id="run-kept", kind="engagement"),
            SimpleNamespace(id="run-owned", kind="engagement"),
            SimpleNamespace(id="run-plan", kind=runs_repo.PLANNING),
        ]

    fake_redis.queue["kept-job"] = SimpleNamespace(function="run_engagement", args=("run-kept",))
    fake_redis.keys["run-owner:run-owned"] = "worker-a"
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "list_by_status", fake_list_by_status)

    await tasks.resume_running({"redis": fake_redis})

    assert fake_redis.enqueued == [
        ("run_engagement", ("run-kept",), {}),
        ("run_engagement", ("run-owned",), {}),
    ]


async def test_a_job_that_finds_an_owner_looks_once_more_after_its_lease(fake_redis):
    fake_redis.keys["run-owner:run-stale"] = "dead-worker"

    await tasks.run_engagement({"redis": fake_redis}, "run-stale")
    again = ("run_engagement", ("run-stale", True), {"_defer_by": liveness.TAKEOVER_AFTER})
    assert fake_redis.enqueued == [again]

    await tasks.run_engagement({"redis": fake_redis}, "run-stale", True)
    assert fake_redis.enqueued == [again]


def test_the_second_look_comes_after_the_lease_has_expired():
    assert liveness.TAKEOVER_AFTER > liveness.LEASE_TTL


async def test_renewal_takes_the_lease_back_when_redis_forgot_it(fake_redis):
    async with liveness.owning("run-flushed", fake_redis) as lease:
        fake_redis.keys.clear()
        await asyncio.sleep(0.1)
        assert not lease.lost
        assert fake_redis.keys["run-owner:run-flushed"] == lease.token


async def test_acquiring_waits_for_redis_to_come_back(fake_redis):
    fake_redis.down = True

    async def hold():
        async with liveness.owning("run-wait", fake_redis) as lease:
            return lease is not None and not lease.lost

    task = asyncio.create_task(hold())
    await asyncio.sleep(0.4)
    assert not task.done()
    fake_redis.down = False
    assert await asyncio.wait_for(task, timeout=2) is True


async def test_cancelled_acquisition_gives_the_lease_back(fake_redis):
    real_eval = fake_redis.eval
    applied = asyncio.Event()

    async def late_answer(script, numkeys, *args):
        result = await real_eval(script, numkeys, *args)
        if script == liveness._HOLD_OWNER:
            applied.set()
            await asyncio.sleep(30)
        return result

    fake_redis.eval = late_answer
    task = asyncio.create_task(liveness.acquire_owner("run-cut", fake_redis))
    await asyncio.wait_for(applied.wait(), timeout=2)
    assert "run-owner:run-cut" in fake_redis.keys
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert "run-owner:run-cut" not in fake_redis.keys


async def test_lost_ownership_skips_compaction_and_preserves_shared_backend(fake_redis, monkeypatch):
    compacts = []
    closed_agents = []
    backend = _SleepBackend()

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_claim(s, run_id):
        return True

    async def fake_compact(ctx, run_id):
        compacts.append(run_id)

    async def fake_load(self):
        self.session_id = "ses-1"
        self.backend = backend

    async def fake_noop(self, *args, **kwargs):
        return False

    async def fake_orchestrate(self):
        fake_redis.keys["run-owner:run-lost"] = "new-worker"
        await asyncio.sleep(2)

    async def fake_close_agents(self, status):
        closed_agents.append(status)

    async def fake_forget(self):
        return None

    async def fake_watch_control(self):
        await asyncio.sleep(30)

    async def fake_watch_status(self):
        await asyncio.sleep(30)

    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "claim", fake_claim)
    monkeypatch.setattr(tasks, "compact_run", fake_compact)
    monkeypatch.setattr(LiveRunner, "_load", fake_load)
    monkeypatch.setattr(LiveRunner, "_announce_engagement", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_targets", fake_noop)
    monkeypatch.setattr(LiveRunner, "_adopt_kept_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_decide_objective", fake_noop)
    monkeypatch.setattr(LiveRunner, "_connect_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_stage_artifacts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_hosts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_orchestrate", fake_orchestrate)
    monkeypatch.setattr(LiveRunner, "_close_agents", fake_close_agents)
    monkeypatch.setattr(LiveRunner, "_forget_if_deleted", fake_forget)
    monkeypatch.setattr(LiveRunner, "_watch_control", fake_watch_control)
    monkeypatch.setattr(LiveRunner, "_watch_status", fake_watch_status, raising=False)
    backend.start = AsyncMock()

    await tasks.run_engagement({"redis": fake_redis}, "run-lost")

    assert compacts == []
    assert closed_agents == []
    assert backend.closed is False
    assert fake_redis.keys["run-owner:run-lost"] == "new-worker"
    assert fake_redis.enqueued == [
        ("run_engagement", ("run-lost", True), {"_defer_by": liveness.TAKEOVER_AFTER}),
    ]


class _FakeDb:
    def __init__(self) -> None:
        self.committed = False

    async def refresh(self, row, with_for_update: bool = False) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True


@pytest.mark.parametrize(
    ("status", "owned", "should_enqueue"),
    [
        ("paused", True, False),
        ("paused", False, True),
        ("stopped", True, True),
        ("stopped", False, True),
    ],
)
async def test_resume_api_skips_enqueue_only_when_paused_run_has_live_owner(
    fake_redis, monkeypatch, status, owned, should_enqueue
):
    run = SimpleNamespace(
        id="run-api-1",
        session_id="ses-1",
        status=status,
        kind="engagement",
        tokens=10,
        budget_tokens=100,
    )
    queued = []
    published = []

    async def fake_get_run(s, rid):
        return run

    async def fake_lock_session(s, sid):
        return None

    async def fake_no_other(s, sid, allowed=None):
        return None

    async def fake_change(s, row, new_status, allowed, rule):
        row.status = new_status

    async def fake_publish(channel, payload):
        published.append((channel, payload))

    async def fake_enqueue(func, *args, defer_by=None):
        queued.append((func, args, defer_by))

    if owned:
        fake_redis.keys["run-owner:run-api-1"] = "live-worker"

    monkeypatch.setattr(resources, "_get_run", fake_get_run)
    monkeypatch.setattr(resources, "_lock_session", fake_lock_session)
    monkeypatch.setattr(resources, "_ensure_no_other_live_run", fake_no_other)
    monkeypatch.setattr(resources, "_change_run_status", fake_change)
    monkeypatch.setattr(resources.Run, "model_validate", classmethod(lambda cls, obj: obj))
    monkeypatch.setattr(resources.bus, "publish_json", fake_publish)
    monkeypatch.setattr(resources.queue, "enqueue", fake_enqueue)

    db = _FakeDb()
    out = await resources.resume_run("run-api-1", db)

    assert out.status == "running"
    assert db.committed is True
    assert published == [("control:run-api-1", {"action": "resume"})]
    if should_enqueue:
        assert queued == [("run_engagement", ("run-api-1",), None)]
    else:
        assert queued == [("run_engagement", ("run-api-1",), liveness.LEASE_TTL)]
    assert ("run-restart:run-api-1" in fake_redis.keys) is (status == "stopped" and owned)


async def test_saved_stop_cancels_running_command_without_control_message(monkeypatch):
    status = ["running"]

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_get(s, run_id):
        return SimpleNamespace(status=status[0])

    monkeypatch.setattr(control_mod, "session_scope", fake_scope)
    monkeypatch.setattr(control_mod.runs_repo, "get", fake_get)

    runner = LiveRunner(bus=None, run_id="run-stop-poll")
    runner.STATUS_POLL_SEC = 0.02
    runner.backend = _SleepBackend()

    watcher = asyncio.create_task(runner._watch_status())
    call = asyncio.create_task(runner._exec("sleep 30"))
    try:
        for _ in range(50):
            if runner._cmd_tasks:
                break
            await asyncio.sleep(0.01)
        assert runner._cmd_tasks
        status[0] = "stopped"
        res = await asyncio.wait_for(call, timeout=2)
        assert res.exit_code == 130
        assert "interrupted" in res.output
        assert runner.backend.cancelled is True
        assert runner._stop_requested is True
        assert runner._wake_event().is_set()
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


async def test_saved_failed_status_cancels_command_after_transient_db_error(monkeypatch):
    calls = [0]

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_get(s, run_id):
        calls[0] += 1
        if calls[0] == 1:
            raise RuntimeError("transient db error")
        return SimpleNamespace(status="failed")

    monkeypatch.setattr(control_mod, "session_scope", fake_scope)
    monkeypatch.setattr(control_mod.runs_repo, "get", fake_get)

    runner = LiveRunner(bus=None, run_id="run-fail-poll")
    runner.STATUS_POLL_SEC = 0.02
    runner.backend = _SleepBackend()

    watcher = asyncio.create_task(runner._watch_status())
    call = asyncio.create_task(runner._exec("sleep 30"))
    try:
        for _ in range(50):
            if runner._cmd_tasks:
                break
            await asyncio.sleep(0.01)
        res = await asyncio.wait_for(call, timeout=2)
        assert res.exit_code == 130
        assert runner.backend.cancelled is True
        assert runner._stop_requested is True
        assert calls[0] >= 2
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


async def test_timeout_inside_owned_run_is_not_mistaken_for_lost_ownership(fake_redis):
    with pytest.raises(TimeoutError):
        async with liveness.owning("run-inner-timeout", fake_redis) as lease:
            assert lease is not None
            raise TimeoutError
    assert "run-owner:run-inner-timeout" not in fake_redis.keys


async def test_resume_control_message_wakes_paused_gate(monkeypatch):
    status = ["paused"]
    published = asyncio.Queue()

    class _FakeBus:
        async def subscribe(self, channel):
            while True:
                yield await published.get()

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_get(s, run_id):
        return SimpleNamespace(status=status[0])

    monkeypatch.setattr(control_mod, "session_scope", fake_scope)
    monkeypatch.setattr(control_mod.runs_repo, "get", fake_get)

    runner = LiveRunner(bus=_FakeBus(), run_id="run-gate")
    watcher = asyncio.create_task(runner._watch_control())
    gate = asyncio.create_task(runner._gate())
    try:
        await asyncio.sleep(0.05)
        assert not gate.done()
        status[0] = "running"
        await published.put('{"action": "resume"}')
        await asyncio.wait_for(gate, timeout=0.3)
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


def test_default_liveness_client_is_isolated_per_event_loop():
    async def grab():
        first = liveness._client()
        second = liveness._client()
        assert first is second
        return first

    loop_a = asyncio.run(grab())
    loop_b = asyncio.run(grab())
    assert loop_a is not loop_b


async def test_restart_request_during_previous_owner_cleanup_is_preserved(fake_redis, monkeypatch):
    entered = asyncio.Event()
    finish_cleanup = asyncio.Event()
    claims = []
    compacts = []

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_claim(s, run_id):
        claims.append(run_id)
        return True

    async def fake_run_one(self, run_id):
        entered.set()
        await finish_cleanup.wait()

    async def fake_compact(ctx, run_id):
        compacts.append(run_id)

    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "claim", fake_claim)
    monkeypatch.setattr(tasks.Simulator, "run_one", fake_run_one)
    monkeypatch.setattr(tasks, "compact_run", fake_compact)

    first = asyncio.create_task(tasks.run_engagement({"redis": fake_redis}, "run-restart"))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        await liveness.mark_restart("run-restart", fake_redis)
        await tasks.run_engagement({"redis": fake_redis}, "run-restart")
        await tasks.run_engagement({"redis": fake_redis}, "run-restart", True)
        assert claims == ["run-restart"]
        again = ("run_engagement", ("run-restart", True), {"_defer_by": liveness.TAKEOVER_AFTER})
        assert fake_redis.enqueued == [again, again]

        finish_cleanup.set()
        await asyncio.wait_for(first, timeout=2)
    finally:
        finish_cleanup.set()
        if not first.done():
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)

    assert compacts == []
    assert "run-restart:run-restart" not in fake_redis.keys
    assert fake_redis.enqueued == [again, again, ("run_engagement", ("run-restart",), {})]


async def test_exec_reraises_cancellation_when_ownership_is_lost(fake_redis):
    backend = _SleepBackend()
    returned = []

    with pytest.raises(liveness.RunOwnershipLost):
        async with liveness.owning("run-exec-lost", fake_redis) as lease:
            assert lease is not None
            runner = LiveRunner(bus=None, run_id="run-exec-lost", lease=lease)
            runner.backend = backend

            async def steal():
                for _ in range(50):
                    if runner._cmd_tasks:
                        break
                    await asyncio.sleep(0.01)
                fake_redis.keys["run-owner:run-exec-lost"] = "other-worker"

            stealer = asyncio.create_task(steal())
            try:
                res = await runner._exec("sleep 30")
                returned.append(res)
            finally:
                stealer.cancel()
                await asyncio.gather(stealer, return_exceptions=True)

    assert returned == []
    assert backend.cancelled is True


async def test_lost_ownership_cancels_vpn_bridge_tasks_without_disconnecting_tunnel(fake_redis, monkeypatch):
    backend = _SleepBackend()
    bridge_cancelled = False
    disconnects = []
    handovers = []

    async def bridge_loop():
        nonlocal bridge_cancelled
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            bridge_cancelled = True
            raise

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_claim(s, run_id):
        return True

    async def fake_load(self):
        self.session_id = "ses-vpn"
        self.backend = backend
        self._vpn_tasks().append(asyncio.create_task(bridge_loop()))

    async def fake_noop(self, *args, **kwargs):
        return False

    async def fake_disconnect(self, *args, **kwargs):
        disconnects.append(True)

    async def fake_handover(self):
        handovers.append(True)
        return True

    async def fake_orchestrate(self):
        fake_redis.keys["run-owner:run-vpn-lost"] = "new-worker"
        await asyncio.sleep(2)

    async def fake_watch(self):
        await asyncio.sleep(30)

    monkeypatch.setattr(settings, "run_mode", "live")
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "claim", fake_claim)
    monkeypatch.setattr(tasks, "compact_run", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_load", fake_load)
    monkeypatch.setattr(LiveRunner, "_announce_engagement", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_targets", fake_noop)
    monkeypatch.setattr(LiveRunner, "_adopt_kept_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_decide_objective", fake_noop)
    monkeypatch.setattr(LiveRunner, "_connect_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_stage_artifacts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_hosts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_orchestrate", fake_orchestrate)
    monkeypatch.setattr(LiveRunner, "_disconnect_vpn", fake_disconnect)
    monkeypatch.setattr(LiveRunner, "_hand_over_vpn", fake_handover)
    monkeypatch.setattr(LiveRunner, "_close_agents", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_forget_if_deleted", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_watch_control", fake_watch)
    monkeypatch.setattr(LiveRunner, "_watch_status", fake_watch)
    backend.start = AsyncMock()

    await tasks.run_engagement({"redis": fake_redis}, "run-vpn-lost")

    assert bridge_cancelled is True
    assert disconnects == []
    assert handovers == []
    assert backend.closed is False


async def test_slow_acquire_past_lease_deadline_raises_without_starting_body(fake_redis):
    entered = []
    real_eval = fake_redis.eval

    async def slow_eval(script, numkeys, *args):
        if script == liveness._HOLD_OWNER:
            await asyncio.sleep(0.25)
        return await real_eval(script, numkeys, *args)

    fake_redis.eval = slow_eval

    with pytest.raises(liveness.RunOwnershipLost):
        async with liveness.owning("run-slow-set", fake_redis) as lease:
            entered.append(lease)

    assert entered == []
    assert "run-owner:run-slow-set" not in fake_redis.keys


async def test_slow_acquire_shortens_remaining_local_deadline(fake_redis):
    real_eval = fake_redis.eval

    async def delayed_eval(script, numkeys, *args):
        if script == liveness._HOLD_OWNER:
            await asyncio.sleep(0.12)
        return await real_eval(script, numkeys, *args)

    fake_redis.eval = delayed_eval
    loop = asyncio.get_running_loop()

    with pytest.raises(liveness.RunOwnershipLost):
        async with liveness.owning("run-short-deadline", fake_redis) as lease:
            assert lease is not None
            body_entered = loop.time()
            fake_redis.down = True
            await asyncio.sleep(2)

    elapsed_in_body = loop.time() - body_entered
    assert elapsed_in_body < 0.15


async def test_restart_marker_is_scoped_to_owner_lease_token(fake_redis):
    assert await liveness.mark_restart("run-scoped", fake_redis) is False
    assert "run-restart:run-scoped" not in fake_redis.keys

    fake_redis.keys["run-owner:run-scoped"] = "tok-a"
    assert await liveness.mark_restart("run-scoped", fake_redis) is True
    assert fake_redis.keys["run-restart:run-scoped"] == "tok-a"

    await liveness.clear_restart("run-scoped", fake_redis, except_token="tok-a")
    assert fake_redis.keys["run-restart:run-scoped"] == "tok-a"

    assert await liveness.take_restart("run-scoped", "tok-b", fake_redis) is False
    assert fake_redis.keys["run-restart:run-scoped"] == "tok-a"

    assert await liveness.take_restart("run-scoped", "tok-a", fake_redis) is True
    assert "run-restart:run-scoped" not in fake_redis.keys

    fake_redis.keys["run-restart:run-scoped"] = "tok-old"
    await liveness.clear_restart("run-scoped", fake_redis, except_token="tok-new")
    assert "run-restart:run-scoped" not in fake_redis.keys

    fake_redis.keys["run-restart:run-scoped"] = "tok-any"
    await liveness.clear_restart("run-scoped", fake_redis)
    assert "run-restart:run-scoped" not in fake_redis.keys


async def test_exiting_worker_does_not_consume_successor_restart_marker(fake_redis, monkeypatch):
    real_release = liveness.release_owner
    successor_token = "tok-successor"
    first_release_done = False

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_claim(s, run_id):
        return True

    async def fake_run_one(self, run_id):
        return None

    async def release_then_successor_marks(run_id, token, r=None):
        nonlocal first_release_done
        await real_release(run_id, token, r)
        if not first_release_done:
            first_release_done = True
            fake_redis.keys[f"run-owner:{run_id}"] = successor_token
            await liveness.mark_restart(run_id, fake_redis)

    monkeypatch.setattr(settings, "run_mode", "sim")
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "claim", fake_claim)
    monkeypatch.setattr(tasks.Simulator, "run_one", fake_run_one)
    monkeypatch.setattr(tasks, "compact_run", AsyncMock())
    monkeypatch.setattr(liveness, "release_owner", release_then_successor_marks)

    await tasks.run_engagement({"redis": fake_redis}, "run-handoff")

    assert fake_redis.keys["run-restart:run-handoff"] == successor_token
    assert fake_redis.enqueued == []
    assert await liveness.take_restart("run-handoff", successor_token, fake_redis) is True
    assert "run-restart:run-handoff" not in fake_redis.keys


@pytest.mark.parametrize("lose_during", ["handover", "disconnect"])
async def test_late_lease_loss_aborts_remaining_runner_cleanup_steps(monkeypatch, lose_during):
    lease = liveness.RunLease("run-late-loss", "tok-1")
    backend = _SleepBackend()
    calls: list[str] = []
    bridge_started = asyncio.Event()
    bridge_cancelled = False

    async def bridge_loop():
        nonlocal bridge_cancelled
        bridge_started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            bridge_cancelled = True
            raise

    async def fake_load(self):
        self.session_id = "ses-late"
        self.backend = backend
        self._pivot = SimpleNamespace(close=AsyncMock(side_effect=lambda: calls.append("pivot")))
        self._browser = SimpleNamespace(stop=AsyncMock(side_effect=lambda: calls.append("browser")))
        self._vpn_tasks().append(asyncio.create_task(bridge_loop()))
        await bridge_started.wait()

    async def fake_noop(self, *args, **kwargs):
        return False

    async def fake_handover(self):
        calls.append("handover")
        if lose_during == "handover":
            lease._lost = True
        return False

    async def fake_disconnect(self, *args, **kwargs):
        calls.append("disconnect")
        if lose_during == "disconnect":
            lease._lost = True

    async def fake_watch(self):
        await asyncio.sleep(30)

    monkeypatch.setattr(LiveRunner, "_load", fake_load)
    monkeypatch.setattr(LiveRunner, "_announce_engagement", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_targets", fake_noop)
    monkeypatch.setattr(LiveRunner, "_adopt_kept_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_decide_objective", fake_noop)
    monkeypatch.setattr(LiveRunner, "_connect_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_stage_artifacts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_hosts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_orchestrate", fake_noop)
    monkeypatch.setattr(LiveRunner, "_objective_closing", fake_noop)
    monkeypatch.setattr(LiveRunner, "_limit_closing", fake_noop)
    monkeypatch.setattr(LiveRunner, "_cleanup_target", fake_noop)
    monkeypatch.setattr(LiveRunner, "_close_objective", fake_noop)
    monkeypatch.setattr(LiveRunner, "_hand_over_vpn", fake_handover)
    monkeypatch.setattr(LiveRunner, "_disconnect_vpn", fake_disconnect)
    monkeypatch.setattr(LiveRunner, "_close_agents", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_forget_if_deleted", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_watch_control", fake_watch)
    monkeypatch.setattr(LiveRunner, "_watch_status", fake_watch)
    monkeypatch.setattr(LiveRunner, "_report_failure", AsyncMock(return_value="boom"))

    @asynccontextmanager
    async def fake_scope():
        yield object()

    import redcell_core.engine.runner as runner_mod

    monkeypatch.setattr(runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(runner_mod.runs_repo, "get", AsyncMock(return_value=SimpleNamespace(status="stopped")))
    backend.start = AsyncMock()

    runner = LiveRunner(bus=None, run_id="run-late-loss", lease=lease)
    await runner.run()

    expected = ["handover"] if lose_during == "handover" else ["handover", "disconnect"]
    assert calls == expected
    assert backend.closed is False
    assert bridge_cancelled is True


@pytest.mark.parametrize("lose_when", ["before", "during_stop"])
async def test_lease_loss_during_vpn_teardown_aborts_container_commands(monkeypatch, lose_when):
    from redcell_core.engine.vpn import OPENVPN, VpnSpec, VpnTunnel

    lease = liveness.RunLease("run-vpn-abort", "tok-1")
    commands: list[str] = []
    saved_states: list[dict] = []
    events: list[str] = []

    class _FakeBackend:
        async def run(self, command: str, on_output=None) -> ExecResult:
            commands.append(command)
            if lose_when == "during_stop":
                lease._lost = True
            return ExecResult(exit_code=0, output="")

    spec = VpnSpec(profile_id="prof-1", name="corp", kind=OPENVPN, config="client\n")
    tunnel = VpnTunnel(_FakeBackend(), spec)
    tunnel.status = "connected"

    runner = LiveRunner(bus=None, run_id="run-vpn-abort", lease=lease)
    runner.session_id = "ses-vpn-abort"
    runner._vpn = tunnel

    async def fake_save(state):
        saved_states.append(state)
        return True

    async def fake_event(source, typ, text):
        events.append(text)

    monkeypatch.setattr(runner, "_save_vpn_state", fake_save)
    monkeypatch.setattr(runner, "_event", fake_event)

    if lose_when == "before":
        lease._lost = True

    await runner._disconnect_vpn("the run ended")

    assert len(commands) == (0 if lose_when == "before" else 1)
    assert tunnel.status == "connected"
    assert saved_states == []
    assert events == []


async def test_bridge_cleanup_wait_is_bounded_after_lease_loss(fake_redis, monkeypatch):
    import redcell_core.engine.run.vpn as vpn_mod

    monkeypatch.setattr(vpn_mod, "BRIDGE_CLOSE_WAIT", 0.05)
    lease = liveness.RunLease("run-bridge-timeout", "tok-1")
    started = asyncio.Event()
    release = asyncio.Event()
    cancelled = asyncio.Event()
    backend = _SleepBackend()

    async def stubborn_bridge():
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            while not release.is_set():
                with contextlib.suppress(asyncio.CancelledError):
                    await release.wait()

    stubborn_task: list[asyncio.Task] = []

    async def fake_load(self):
        self.session_id = "ses-bridge"
        self.backend = backend
        task = asyncio.create_task(stubborn_bridge())
        stubborn_task.append(task)
        self._vpn_tasks().append(task)
        await started.wait()

    async def fake_noop(self, *args, **kwargs):
        return False

    async def fake_orchestrate(self):
        lease._lost = True

    async def fake_watch(self):
        await asyncio.sleep(30)

    monkeypatch.setattr(LiveRunner, "_load", fake_load)
    monkeypatch.setattr(LiveRunner, "_announce_engagement", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_targets", fake_noop)
    monkeypatch.setattr(LiveRunner, "_adopt_kept_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_decide_objective", fake_noop)
    monkeypatch.setattr(LiveRunner, "_connect_vpn", fake_noop)
    monkeypatch.setattr(LiveRunner, "_stage_artifacts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_seed_hosts", fake_noop)
    monkeypatch.setattr(LiveRunner, "_orchestrate", fake_orchestrate)
    monkeypatch.setattr(LiveRunner, "_objective_closing", fake_noop)
    monkeypatch.setattr(LiveRunner, "_limit_closing", fake_noop)
    monkeypatch.setattr(LiveRunner, "_cleanup_target", fake_noop)
    monkeypatch.setattr(LiveRunner, "_close_objective", fake_noop)
    monkeypatch.setattr(LiveRunner, "_close_agents", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_forget_if_deleted", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_watch_control", fake_watch)
    monkeypatch.setattr(LiveRunner, "_watch_status", fake_watch)
    monkeypatch.setattr(LiveRunner, "_report_failure", AsyncMock(return_value="boom"))

    @asynccontextmanager
    async def fake_scope():
        yield object()

    import redcell_core.engine.runner as runner_mod

    monkeypatch.setattr(runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(runner_mod.runs_repo, "get", AsyncMock(return_value=SimpleNamespace(status="stopped")))
    backend.start = AsyncMock()

    runner = LiveRunner(bus=None, run_id="run-bridge-timeout", lease=lease)
    try:
        await asyncio.wait_for(runner.run(), timeout=0.5)
        assert cancelled.is_set()
        assert not release.is_set()
        assert backend.closed is False
    finally:
        release.set()
        if stubborn_task:
            await asyncio.gather(*stubborn_task, return_exceptions=True)


async def test_a_late_answer_to_the_first_ask_still_gives_one_owner(fake_redis, monkeypatch):
    monkeypatch.setattr(steer, "REDIS_ANSWER", 0.05)
    real_eval = fake_redis.eval
    asks = []

    async def first_answer_is_late(script, numkeys, *args):
        result = await real_eval(script, numkeys, *args)
        if script == liveness._HOLD_OWNER:
            asks.append(args[1])
            if len(asks) == 1:
                await asyncio.sleep(0.2)
        return result

    fake_redis.eval = first_answer_is_late
    token, _ = await liveness.acquire_owner("run-late", fake_redis)
    assert asks == [token, token]
    assert fake_redis.keys["run-owner:run-late"] == token


async def test_a_worker_without_its_lease_starts_no_command():
    lease = liveness.RunLease("run-fenced", "tok-1")
    lease._lost = True
    runner = LiveRunner(bus=None, run_id="run-fenced", lease=lease)
    runner.backend = SimpleNamespace(run=AsyncMock())
    with pytest.raises(asyncio.CancelledError):
        await runner._exec("id")
    runner.backend.run.assert_not_called()


@pytest.mark.parametrize("already_kept", [False, True])
async def test_lease_loss_during_handover_closes_only_bridges_still_owned(monkeypatch, already_kept):
    import redcell_core.engine.run.vpn as vpn_mod

    lease = liveness.RunLease("run-handover", "tok-1")
    waiting = asyncio.Event()
    keeper = SimpleNamespace(kept=None)
    keeper.get = lambda session_id: keeper.kept
    bridge = asyncio.create_task(asyncio.sleep(30))

    async def fake_load(self):
        self.session_id = "ses-handover"
        self._vpn_tasks().append(bridge)
        raise RuntimeError("stop here")

    async def fake_handover(self):
        if already_kept:
            keeper.kept = SimpleNamespace(run_id=self.run_id, tasks=[bridge])
        waiting.set()
        await asyncio.sleep(30)

    @asynccontextmanager
    async def fake_scope():
        yield object()

    import redcell_core.engine.runner as runner_mod

    monkeypatch.setattr(vpn_mod, "get_vpn_keeper", lambda: keeper)
    monkeypatch.setattr(runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(runner_mod.runs_repo, "set_failed", AsyncMock(return_value=None))
    monkeypatch.setattr(runner_mod.sessions_repo, "get", AsyncMock(return_value=None))
    monkeypatch.setattr(runner_mod.notifications_repo, "notify", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_load", fake_load)
    monkeypatch.setattr(LiveRunner, "_report_failure", AsyncMock(return_value="boom"))
    monkeypatch.setattr(LiveRunner, "_cleanup_target", AsyncMock())
    monkeypatch.setattr(LiveRunner, "_hand_over_vpn", fake_handover)

    task = asyncio.create_task(LiveRunner(bus=None, run_id="run-handover", lease=lease).run())
    try:
        await asyncio.wait_for(waiting.wait(), timeout=2)
        lease._lost = True
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert bridge.cancelled() is not already_kept
    finally:
        bridge.cancel()
        await asyncio.gather(bridge, return_exceptions=True)


async def test_resume_running_enqueues_orphaned_queued_runs_and_skips_waiting(fake_redis, monkeypatch):
    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_list_by_status(s, status):
        if status == "running":
            return []
        if status == "queued":
            return [
                SimpleNamespace(id="run-orphan", kind="engagement"),
                SimpleNamespace(id="run-waiting", kind="engagement"),
                SimpleNamespace(id="run-plan", kind=runs_repo.PLANNING),
            ]
        return []

    fake_redis.queue["waiting-job"] = SimpleNamespace(function="run_engagement", args=("run-waiting",))
    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(tasks.runs_repo, "list_by_status", fake_list_by_status)

    await tasks.resume_running({"redis": fake_redis})

    assert fake_redis.enqueued == [
        ("run_engagement", ("run-orphan",), {}),
    ]
