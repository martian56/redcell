import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core.engine import vpn_keeper as keeper_mod
from redcell_core.engine.run import vpn as run_vpn
from redcell_core.engine.run.vpn import VpnMixin
from redcell_core.engine.vpn import VpnError
from redcell_core.engine.vpn_keeper import KeptVpn, VpnKeeper, persist_vpn_state
from redcell_core.repositories import sessions as sessions_repo
from sqlalchemy.dialects import postgresql


class _Bus:
    async def publish(self, channel, data):
        pass

    async def publish_json(self, channel, payload):
        pass

    async def subscribe(self, channel):
        if False:
            yield ""


class _FakeDb:
    def __init__(self, initial: dict[str, dict | None] | None = None):
        self.rows: dict[str, SimpleNamespace] = {
            sid: SimpleNamespace(id=sid, vpn_state=state)
            for sid, state in (initial or {}).items()
        }
        self.fail_updates = 0
        self.update_calls = 0
        self.get_calls: list[tuple[str, bool]] = []

    def install(self, monkeypatch) -> None:
        db = self

        @asynccontextmanager
        async def fake_scope():
            yield object()

        async def fake_get(s, sid, *, for_update: bool = False):
            db.get_calls.append((sid, for_update))
            return db.rows.get(sid)

        async def fake_update(s, sid, data):
            db.update_calls += 1
            if db.fail_updates > 0:
                db.fail_updates -= 1
                raise RuntimeError("database unavailable")
            row = db.rows.setdefault(sid, SimpleNamespace(id=sid, vpn_state=None))
            if "vpn_state" in data:
                row.vpn_state = data["vpn_state"]
            return row

        async def fake_record_status(s, profile_id, **kw):
            pass

        monkeypatch.setattr(keeper_mod, "session_scope", fake_scope)
        monkeypatch.setattr(keeper_mod.sessions_repo, "get", fake_get)
        monkeypatch.setattr(keeper_mod.sessions_repo, "update", fake_update)
        monkeypatch.setattr(keeper_mod.vpn_repo, "record_status", fake_record_status)


class _Backend:
    name = "redcell-exec-test"

    def __init__(self):
        self.closed = 0

    async def close(self):
        self.closed += 1


class _Tunnel:
    def __init__(self, *, reconnect_fn=None, healthy_fn=None, disconnect_fn=None):
        self.spec = SimpleNamespace(profile_id="vpn-1", name="lab", kind="openvpn", label="OpenVPN")
        self.status = "connected"
        self.interface = "rcvpn0"
        self.tunnel_ip = "10.10.14.7"
        self.routes = ["10.10.10.0/23"]
        self.error = None
        self._reconnect_fn = reconnect_fn
        self._healthy_fn = healthy_fn
        self._disconnect_fn = disconnect_fn
        self.disconnected = 0

    def state(self):
        from redcell_core.repositories import ids

        return {
            "status": self.status,
            "profile_id": self.spec.profile_id,
            "kind": self.spec.kind,
            "interface": self.interface,
            "tunnel_ip": self.tunnel_ip,
            "routes": list(self.routes),
            "error": self.error,
            "updated_at": ids.now_iso(),
        }

    async def healthy(self):
        if self._healthy_fn is not None:
            return await self._healthy_fn()
        return False, "dropped"

    async def reconnect(self):
        if self._reconnect_fn is not None:
            await self._reconnect_fn()
            return
        self.status = "connected"

    async def disconnect(self):
        self.disconnected += 1
        if self._disconnect_fn is not None:
            await self._disconnect_fn()
        self.status = "disconnected"


class _Runner(VpnMixin):
    def __init__(self, session_id: str, run_id: str, tunnel: _Tunnel):
        self.session_id = session_id
        self.run_id = run_id
        self.backend = _Backend()
        self._vpn_spec = tunnel.spec
        self._vpn = tunnel
        self._listener_tasks = []
        self.events: list[tuple[str, str, str]] = []
        self.messages: list[str] = []
        self._vpn_event().set()

    async def _event(self, source: str, typ: str, text: str) -> None:
        self.events.append((source, typ, text))

    async def _message_operator(self, text: str) -> dict:
        self.messages.append(text)
        return {"sent": True}


async def test_persist_vpn_state_reports_success_and_failure(monkeypatch):
    db = _FakeDb({"ses-1": {"status": "connected", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    db.fail_updates = 1

    first = await persist_vpn_state("ses-1", "run-1", {"status": "disconnected", "kept": False})
    assert first is False
    assert db.rows["ses-1"].vpn_state["status"] == "connected"

    second = await persist_vpn_state("ses-1", "run-1", {"status": "disconnected", "kept": False})
    assert second is True
    assert db.rows["ses-1"].vpn_state["status"] == "disconnected"


async def test_keeper_teardown_retries_failed_disconnect_save(monkeypatch):
    db = _FakeDb({"ses-k": {"status": "connected", "kept": True, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 0.01)

    keeper = VpnKeeper(_Bus())
    backend = _Backend()
    tunnel = _Tunnel()
    kept = KeptVpn(session_id="ses-k", run_id="run-1", backend=backend, tunnel=tunnel, tasks=[])

    async def noop_event(kept_obj, typ, text):
        pass

    monkeypatch.setattr(keeper, "_event", noop_event)

    db.fail_updates = 2
    await keeper._teardown(kept, "the operator disconnected it")
    assert backend.closed == 1
    assert tunnel.disconnected == 1
    assert db.rows["ses-k"].vpn_state["status"] == "connected"

    for _ in range(100):
        if db.rows["ses-k"].vpn_state["status"] == "disconnected":
            break
        await asyncio.sleep(0.01)

    assert db.rows["ses-k"].vpn_state["status"] == "disconnected"
    assert db.rows["ses-k"].vpn_state["kept"] is False
    assert db.update_calls >= 3
    if keeper._pending_task is not None:
        await asyncio.wait_for(keeper._pending_task, timeout=1.0)
    assert not keeper._pending_disconnects


async def test_runner_disconnect_retries_failed_save_through_keeper(monkeypatch):
    db = _FakeDb({"ses-r": {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 0.01)

    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    runner = _Runner("ses-r", "run-1", _Tunnel())
    db.fail_updates = 2
    await runner._disconnect_vpn("the run ended")
    assert runner._vpn is None
    assert db.rows["ses-r"].vpn_state["status"] == "connected"

    for _ in range(100):
        if db.rows["ses-r"].vpn_state["status"] == "disconnected":
            break
        await asyncio.sleep(0.01)

    assert db.rows["ses-r"].vpn_state["status"] == "disconnected"
    assert db.rows["ses-r"].vpn_state["kept"] is False
    if keeper._pending_task is not None:
        await asyncio.wait_for(keeper._pending_task, timeout=1.0)
    assert not keeper._pending_disconnects


async def test_newer_connection_is_not_overwritten_by_stale_disconnect_retry(monkeypatch):
    db = _FakeDb({
        "ses-new": {
            "status": "connected",
            "kept": False,
            "profile_id": "vpn-1",
            "tunnel_ip": "10.10.14.7",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    })
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 0.05)

    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    runner1 = _Runner("ses-new", "run-1", _Tunnel())
    db.fail_updates = 1
    await runner1._disconnect_vpn("run 1 ended")
    assert db.rows["ses-new"].vpn_state["status"] == "connected"

    saved = await persist_vpn_state(
        "ses-new",
        "run-2",
        {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.99"},
    )
    assert saved is True
    assert db.rows["ses-new"].vpn_state["tunnel_ip"] == "10.10.14.99"

    await asyncio.sleep(0.1)
    if keeper._pending_task is not None:
        await asyncio.wait_for(keeper._pending_task, timeout=1.0)
    assert not keeper._pending_disconnects
    assert db.rows["ses-new"].vpn_state["status"] == "connected"
    assert db.rows["ses-new"].vpn_state["run_id"] == "run-2"
    assert db.rows["ses-new"].vpn_state["tunnel_ip"] == "10.10.14.99"


async def test_disconnect_vpn_serializes_with_in_flight_recover(monkeypatch):
    db = _FakeDb({"ses-lock": {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    in_reconnect = asyncio.Event()
    finish_reconnect = asyncio.Event()
    order: list[str] = []

    async def slow_reconnect():
        order.append("reconnect_start")
        in_reconnect.set()
        await finish_reconnect.wait()
        tunnel.status = "connected"
        order.append("reconnect_end")

    async def track_disconnect():
        order.append("disconnect")

    tunnel = _Tunnel(reconnect_fn=slow_reconnect, disconnect_fn=track_disconnect)
    runner = _Runner("ses-lock", "run-1", tunnel)

    recover_task = asyncio.create_task(runner._vpn_recover("tunnel dropped", manual=True))
    await in_reconnect.wait()

    disconnect_task = asyncio.create_task(runner._disconnect_vpn("the operator disconnected it"))
    await asyncio.sleep(0.02)
    assert not disconnect_task.done()
    assert order == ["reconnect_start"]

    finish_reconnect.set()
    recover_res = await recover_task
    await disconnect_task

    assert recover_res["ok"] is False
    assert order == ["reconnect_start", "reconnect_end", "disconnect"]
    assert runner._vpn is None
    assert not runner._vpn_event().is_set()
    assert db.rows["ses-lock"].vpn_state["status"] == "disconnected"


async def test_disconnect_vpn_wakes_recover_during_backoff_sleep(monkeypatch):
    db = _FakeDb({"ses-sleep": {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    monkeypatch.setattr(run_vpn, "RECONNECT_BACKOFF", (60.0, 60.0, 60.0))

    failed_once = asyncio.Event()

    async def fail_reconnect():
        failed_once.set()
        raise VpnError("handshake timed out")

    tunnel = _Tunnel(reconnect_fn=fail_reconnect)
    runner = _Runner("ses-sleep", "run-1", tunnel)

    recover_task = asyncio.create_task(runner._vpn_recover("tunnel dropped", manual=False))
    await failed_once.wait()
    await asyncio.sleep(0.02)

    await asyncio.wait_for(runner._disconnect_vpn("the operator disconnected it"), timeout=1.0)
    recover_res = await asyncio.wait_for(recover_task, timeout=1.0)

    assert recover_res["ok"] is False
    assert runner.messages == []
    assert db.rows["ses-sleep"].vpn_state["status"] == "disconnected"


async def test_keeper_teardown_serializes_with_in_flight_recover(monkeypatch):
    db = _FakeDb({"ses-kt": {"status": "connected", "kept": True, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)

    in_reconnect = asyncio.Event()
    finish_reconnect = asyncio.Event()
    order: list[str] = []

    async def slow_reconnect():
        order.append("reconnect_start")
        in_reconnect.set()
        await finish_reconnect.wait()
        tunnel.status = "connected"
        order.append("reconnect_end")

    async def track_disconnect():
        order.append("disconnect")

    tunnel = _Tunnel(reconnect_fn=slow_reconnect, disconnect_fn=track_disconnect)
    backend = _Backend()
    keeper = VpnKeeper(_Bus())

    async def noop_event(kept_obj, typ, text):
        pass

    monkeypatch.setattr(keeper, "_event", noop_event)

    kept = KeptVpn(session_id="ses-kt", run_id="run-1", backend=backend, tunnel=tunnel, tasks=[])
    keeper._kept["ses-kt"] = kept

    recover_task = asyncio.create_task(keeper._recover(kept, "dropped", attempts=1))
    await in_reconnect.wait()

    release_task = asyncio.create_task(keeper.release("ses-kt", "the operator disconnected it"))
    await asyncio.sleep(0.02)
    assert not release_task.done()
    assert order == ["reconnect_start"]

    finish_reconnect.set()
    await recover_task
    released = await release_task

    assert released is True
    assert order == ["reconnect_start", "reconnect_end", "disconnect"]
    assert backend.closed == 1
    assert db.rows["ses-kt"].vpn_state["status"] == "disconnected"
    assert db.rows["ses-kt"].vpn_state["kept"] is False


async def test_same_tick_newer_run_connection_is_not_overwritten_by_stale_disconnect(monkeypatch):
    from redcell_core.repositories import ids

    db = _FakeDb({
        "ses-tick": {
            "status": "connected",
            "kept": False,
            "run_id": "run-1",
            "profile_id": "vpn-1",
            "tunnel_ip": "10.10.14.7",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    })
    db.install(monkeypatch)
    monkeypatch.setattr(ids, "now_iso", lambda: "2026-01-01T00:01:00+00:00")
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 0.02)

    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    runner1 = _Runner("ses-tick", "run-1", _Tunnel())
    db.fail_updates = 1
    await runner1._disconnect_vpn("run 1 ended")
    assert db.rows["ses-tick"].vpn_state["status"] == "connected"

    saved = await persist_vpn_state(
        "ses-tick",
        "run-2",
        {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.88"},
    )
    assert saved is True

    await asyncio.sleep(0.08)
    if keeper._pending_task is not None:
        await asyncio.wait_for(keeper._pending_task, timeout=1.0)
    assert not keeper._pending_disconnects
    assert db.rows["ses-tick"].vpn_state["status"] == "connected"
    assert db.rows["ses-tick"].vpn_state["run_id"] == "run-2"
    assert db.rows["ses-tick"].vpn_state["tunnel_ip"] == "10.10.14.88"


async def test_keeper_keep_clears_pending_disconnect_when_replacing_old_tunnel(monkeypatch):
    db = _FakeDb({"ses-rep": {"status": "connected", "kept": True, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 0.02)
    monkeypatch.setattr(keeper_mod, "WATCH_INTERVAL", 60.0)

    keeper = VpnKeeper(_Bus())

    async def noop_event(kept_obj, typ, text):
        pass

    monkeypatch.setattr(keeper, "_event", noop_event)

    old_backend = _Backend()
    old_tunnel = _Tunnel()
    old_kept = KeptVpn(session_id="ses-rep", run_id="run-1", backend=old_backend, tunnel=old_tunnel, tasks=[])
    keeper._kept["ses-rep"] = old_kept

    new_backend = _Backend()
    new_tunnel = _Tunnel()
    new_tunnel.tunnel_ip = "10.10.14.55"
    new_kept = KeptVpn(session_id="ses-rep", run_id="run-2", backend=new_backend, tunnel=new_tunnel, tasks=[])

    db.fail_updates = 1
    try:
        await keeper.keep(new_kept)
        await asyncio.sleep(0.08)
        if keeper._pending_task is not None:
            await asyncio.wait_for(keeper._pending_task, timeout=1.0)
        assert not keeper._pending_disconnects
        assert old_backend.closed == 1
        assert db.rows["ses-rep"].vpn_state["status"] == "connected"
        assert db.rows["ses-rep"].vpn_state["kept"] is True
        assert db.rows["ses-rep"].vpn_state["tunnel_ip"] == "10.10.14.55"
    finally:
        keeper.take("ses-rep")
        if keeper._control is not None:
            keeper._control.cancel()
        if keeper._pending_task is not None:
            keeper._pending_task.cancel()


async def test_keeper_recover_wakes_during_backoff_when_released(monkeypatch):
    db = _FakeDb({"ses-ksleep": {"status": "connected", "kept": True, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "RECONNECT_BACKOFF", (60.0, 60.0, 60.0))

    failed_once = asyncio.Event()

    async def fail_reconnect():
        failed_once.set()
        raise VpnError("handshake timed out")

    tunnel = _Tunnel(reconnect_fn=fail_reconnect)
    backend = _Backend()
    keeper = VpnKeeper(_Bus())

    async def noop_event(kept_obj, typ, text):
        pass

    monkeypatch.setattr(keeper, "_event", noop_event)

    kept = KeptVpn(session_id="ses-ksleep", run_id="run-1", backend=backend, tunnel=tunnel, tasks=[])
    keeper._kept["ses-ksleep"] = kept

    recover_task = asyncio.create_task(keeper._recover(kept, "dropped", attempts=3))
    await failed_once.wait()
    await asyncio.sleep(0.02)

    released = await asyncio.wait_for(keeper.release("ses-ksleep", "the operator disconnected it"), timeout=1.0)
    await asyncio.wait_for(recover_task, timeout=1.0)

    assert released is True
    assert backend.closed == 1
    assert db.rows["ses-ksleep"].vpn_state["status"] == "disconnected"
    assert db.rows["ses-ksleep"].vpn_state["kept"] is False


async def test_disconnect_during_recover_health_check_prevents_reconnect(monkeypatch):
    db = _FakeDb({"ses-after": {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    in_healthy = asyncio.Event()
    finish_healthy = asyncio.Event()
    reconnect_calls = 0

    async def slow_healthy():
        in_healthy.set()
        await finish_healthy.wait()
        return False, "dropped"

    async def track_reconnect():
        nonlocal reconnect_calls
        reconnect_calls += 1
        tunnel.status = "connected"

    tunnel = _Tunnel(healthy_fn=slow_healthy, reconnect_fn=track_reconnect)
    runner = _Runner("ses-after", "run-1", tunnel)

    recover_task = asyncio.create_task(runner._vpn_recover("tunnel dropped", manual=False))
    await in_healthy.wait()

    disconnect_task = asyncio.create_task(runner._disconnect_vpn("the operator disconnected it"))
    await asyncio.sleep(0.02)
    finish_healthy.set()

    recover_res = await recover_task
    await disconnect_task

    assert recover_res["ok"] is False
    assert reconnect_calls == 0
    assert runner._vpn is None
    assert not runner._vpn_event().is_set()
    assert db.rows["ses-after"].vpn_state["status"] == "disconnected"


async def test_failed_replacement_connect_during_db_outage_preserves_disconnect_retry(monkeypatch):
    db = _FakeDb({"ses-outage": {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 60.0)

    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    runner1 = _Runner("ses-outage", "run-1", _Tunnel())
    db.fail_updates = 3
    try:
        await runner1._disconnect_vpn("run 1 ended")
        assert "ses-outage" in keeper._pending_disconnects
        assert db.rows["ses-outage"].vpn_state["status"] == "connected"

        class _FailingTunnel(_Tunnel):
            def __init__(self, backend, spec):
                super().__init__()
                self.spec = spec
                self.status = "disconnected"
                self.notes = []

            async def connect(self):
                self.status = "failed"
                self.error = "handshake timed out"
                raise VpnError(self.error)

        monkeypatch.setattr(run_vpn, "VpnTunnel", _FailingTunnel)
        runner2 = _Runner("ses-outage", "run-2", _Tunnel())
        runner2._vpn = None
        runner2.backend.supports_vpn = True

        with pytest.raises(VpnError, match="handshake timed out"):
            await runner2._connect_vpn()

        assert runner2._vpn is None
        assert "ses-outage" in keeper._pending_disconnects
        assert db.fail_updates == 0

        cleared = await keeper.flush_pending_disconnects_once()
        assert cleared == 1
        assert not keeper._pending_disconnects
        assert db.rows["ses-outage"].vpn_state["status"] == "disconnected"
        assert db.rows["ses-outage"].vpn_state["kept"] is False
    finally:
        if keeper._pending_task is not None:
            keeper._pending_task.cancel()


async def test_successful_replacement_connect_during_db_outage_clears_disconnect_retry(monkeypatch):
    db = _FakeDb({"ses-up": {"status": "connected", "kept": False, "profile_id": "vpn-1", "tunnel_ip": "10.10.14.7"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 60.0)
    monkeypatch.setattr(run_vpn, "WATCH_INTERVAL", 60.0)

    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    runner1 = _Runner("ses-up", "run-1", _Tunnel())
    db.fail_updates = 3
    runner2 = _Runner("ses-up", "run-2", _Tunnel())
    runner2._vpn = None
    runner2.backend.supports_vpn = True
    try:
        await runner1._disconnect_vpn("run 1 ended")
        assert "ses-up" in keeper._pending_disconnects

        class _ConnectingTunnel(_Tunnel):
            def __init__(self, backend, spec):
                super().__init__()
                self.spec = spec
                self.status = "disconnected"
                self.notes = []

            async def connect(self):
                self.status = "connected"
                self.tunnel_ip = "10.10.14.99"

        monkeypatch.setattr(run_vpn, "VpnTunnel", _ConnectingTunnel)
        await runner2._connect_vpn()

        assert runner2._vpn is not None
        assert "ses-up" not in keeper._pending_disconnects
        cleared = await keeper.flush_pending_disconnects_once()
        assert cleared == 0
        assert db.rows["ses-up"].vpn_state["status"] == "connected"
    finally:
        for task in runner2._listener_tasks:
            task.cancel()
        if keeper._pending_task is not None:
            keeper._pending_task.cancel()


async def test_persist_vpn_state_locks_session_row_for_freshness_check(monkeypatch):
    db = _FakeDb({"ses-lock-row": {"status": "connected", "kept": False, "updated_at": "2026-01-01T00:00:00+00:00"}})
    db.install(monkeypatch)

    saved = await persist_vpn_state(
        "ses-lock-row",
        "run-1",
        {"status": "disconnected", "kept": False},
        only_if_not_newer_than="2026-01-01T00:01:00+00:00",
    )
    assert saved is True
    assert db.get_calls == [("ses-lock-row", True)]


async def test_sessions_repo_get_for_update_locks_row():
    captured = []

    class _StubSession:
        async def scalar(self, stmt):
            captured.append(stmt)
            return None

    await sessions_repo.get(_StubSession(), "ses-lock-row", for_update=True)
    assert len(captured) == 1
    stmt = captured[0]
    sql = str(stmt.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql
    assert stmt.get_execution_options().get("populate_existing") is True


async def _cancel(task):
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("fail_updates", [0, 1])
async def test_operator_disconnect_cancelled_during_teardown_still_saves_the_state(monkeypatch, fail_updates):
    db = _FakeDb({"ses-c": {"status": "connected", "kept": False, "profile_id": "vpn-1"}})
    db.install(monkeypatch)
    db.fail_updates = fail_updates
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 60.0)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    stopping, finish = asyncio.Event(), asyncio.Event()

    async def slow_disconnect():
        stopping.set()
        await finish.wait()

    tunnel = _Tunnel(disconnect_fn=slow_disconnect)
    runner = _Runner("ses-c", "run-1", tunnel)
    try:
        operator = asyncio.create_task(runner._vpn_operator_disconnect())
        await stopping.wait()
        await _cancel(operator)

        assert await runner._hand_over_vpn() is False
        cleanup = asyncio.create_task(runner._disconnect_vpn())
        await asyncio.sleep(0.02)
        assert not cleanup.done()
        finish.set()
        await asyncio.wait_for(cleanup, timeout=1.0)

        assert tunnel.disconnected == 1
        assert await keeper.flush_pending_disconnects_once() == fail_updates
        assert db.rows["ses-c"].vpn_state["status"] == "disconnected"
        assert [text for _, _, text in runner.events] == ["VPN disconnected: the operator disconnected it"]
    finally:
        if keeper._pending_task is not None:
            keeper._pending_task.cancel()


async def test_operator_disconnect_cancelled_during_the_save_still_saves_the_state(monkeypatch):
    db = _FakeDb({"ses-cs": {"status": "connected", "kept": False, "profile_id": "vpn-1"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    saving, finish = asyncio.Event(), asyncio.Event()
    update = keeper_mod.sessions_repo.update

    async def slow_update(s, sid, data):
        saving.set()
        await finish.wait()
        return await update(s, sid, data)

    monkeypatch.setattr(keeper_mod.sessions_repo, "update", slow_update)
    runner = _Runner("ses-cs", "run-1", _Tunnel())
    operator = asyncio.create_task(runner._vpn_operator_disconnect())
    await saving.wait()
    await _cancel(operator)
    finish.set()
    await asyncio.wait_for(runner._disconnect_vpn(), timeout=1.0)

    assert db.rows["ses-cs"].vpn_state["status"] == "disconnected"


async def test_a_second_operator_disconnect_does_not_post_the_notice_twice(monkeypatch):
    db = _FakeDb({"ses-2x": {"status": "connected", "kept": False, "profile_id": "vpn-1"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    tunnel = _Tunnel()
    runner = _Runner("ses-2x", "run-1", tunnel)

    async with runner._vpn_lock():
        clicks = [asyncio.create_task(runner._vpn_operator_disconnect()) for _ in range(2)]
        await asyncio.sleep(0.02)
    await asyncio.gather(*clicks)

    assert tunnel.disconnected == 1
    assert len(runner.messages) == 1


async def test_run_ending_while_an_operator_disconnect_waits_does_not_keep_the_tunnel(monkeypatch):
    db = _FakeDb({"ses-off": {"status": "connected", "kept": False, "profile_id": "vpn-1"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    reconnecting = asyncio.Event()

    async def slow_reconnect():
        reconnecting.set()
        await asyncio.sleep(3600)

    tunnel = _Tunnel(reconnect_fn=slow_reconnect)
    runner = _Runner("ses-off", "run-1", tunnel)
    shell = asyncio.create_task(asyncio.sleep(3600))
    runner._vpn_tasks().append(shell)
    recover = asyncio.create_task(runner._vpn_recover("tunnel dropped", manual=True))
    await reconnecting.wait()
    operator = asyncio.create_task(runner._vpn_operator_disconnect())
    await asyncio.sleep(0.02)
    recover.cancel()
    operator.cancel()
    try:
        assert await runner._hand_over_vpn() is False
        await asyncio.wait_for(runner._disconnect_vpn(), timeout=1.0)
        await asyncio.gather(recover, operator, shell, return_exceptions=True)

        assert not keeper.kept_session_ids()
        assert shell.cancelled()
        assert tunnel.disconnected == 1
        assert db.rows["ses-off"].vpn_state["status"] == "disconnected"
    finally:
        shell.cancel()
        for kept in list(keeper._kept.values()):
            keeper.take(kept.session_id)
        if keeper._control is not None:
            keeper._control.cancel()


async def test_run_ending_right_after_an_operator_disconnect_does_not_keep_the_tunnel(monkeypatch):
    db = _FakeDb({"ses-tk": {"status": "connected", "kept": False, "profile_id": "vpn-1"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    tunnel = _Tunnel()
    runner = _Runner("ses-tk", "run-1", tunnel)
    shell = asyncio.create_task(asyncio.sleep(3600))
    runner._vpn_tasks().append(shell)
    operator = asyncio.create_task(runner._vpn_operator_disconnect())
    await asyncio.sleep(0)
    assert runner._vpn_operator_off and runner._vpn is tunnel
    operator.cancel()
    try:
        assert await runner._hand_over_vpn() is False
        await asyncio.wait_for(runner._disconnect_vpn(), timeout=1.0)
        await asyncio.gather(operator, shell, return_exceptions=True)

        assert not keeper.kept_session_ids()
        assert shell.cancelled()
        assert tunnel.disconnected == 1
        assert db.rows["ses-tk"].vpn_state["status"] == "disconnected"
    finally:
        shell.cancel()
        for kept in list(keeper._kept.values()):
            keeper.take(kept.session_id)
        if keeper._control is not None:
            keeper._control.cancel()


async def test_an_older_pending_disconnect_does_not_replace_a_newer_one(monkeypatch):
    db = _FakeDb({"ses-q": {"status": "connected", "run_id": "run-2", "updated_at": "2026-01-01T00:02:00+00:00"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 60.0)
    keeper = VpnKeeper(_Bus())
    try:
        keeper.queue_disconnect_save("ses-q", "run-2", {}, disconnected_at="2026-01-01T00:03:00+00:00")
        keeper.queue_disconnect_save("ses-q", "run-1", {}, disconnected_at="2026-01-01T00:01:00+00:00")
        assert keeper._pending_disconnects["ses-q"].run_id == "run-2"

        await keeper.flush_pending_disconnects_once()
        assert db.rows["ses-q"].vpn_state["status"] == "disconnected"
        assert db.rows["ses-q"].vpn_state["run_id"] == "run-2"
    finally:
        keeper._pending_task.cancel()


async def test_disconnect_retry_keeps_a_newer_run_that_connected_before_the_disconnect(monkeypatch):
    db = _FakeDb({"ses-own": {"status": "connected", "run_id": "run-2", "updated_at": "2026-01-01T00:02:00+00:00"}})
    db.install(monkeypatch)
    monkeypatch.setattr(keeper_mod, "DISCONNECT_RETRY_INTERVAL", 60.0)
    keeper = VpnKeeper(_Bus())
    try:
        keeper.queue_disconnect_save("ses-own", "run-1", {}, disconnected_at="2026-01-01T00:03:00+00:00",
                                     connected_at="2026-01-01T00:01:00+00:00")
        await keeper.flush_pending_disconnects_once()
        assert not keeper._pending_disconnects
        assert db.rows["ses-own"].vpn_state["status"] == "connected"
        assert db.rows["ses-own"].vpn_state["run_id"] == "run-2"
    finally:
        keeper._pending_task.cancel()


@pytest.mark.parametrize(("saved_at", "status"), [
    ("2026-01-01T00:02:00+00:00", "connected"),
    ("2026-01-01T00:00:00+00:00", "disconnected")])
async def test_runner_disconnect_only_replaces_rows_older_than_its_own_tunnel(monkeypatch, saved_at, status):
    db = _FakeDb({"ses-row": {"status": "connected", "run_id": "run-other", "updated_at": saved_at}})
    db.install(monkeypatch)
    runner = _Runner("ses-row", "run-1", _Tunnel())
    runner._vpn_connected_at = "2026-01-01T00:01:00+00:00"
    await runner._disconnect_vpn("the run ended")
    assert db.rows["ses-row"].vpn_state["status"] == status


async def test_keeper_teardown_keeps_the_row_of_a_run_that_connected_meanwhile(monkeypatch):
    db = _FakeDb({"ses-kn": {"status": "connected", "run_id": "run-2", "updated_at": "2026-01-01T00:02:00+00:00"}})
    db.install(monkeypatch)
    keeper = VpnKeeper(_Bus())

    async def noop_event(kept_obj, typ, text):
        pass

    monkeypatch.setattr(keeper, "_event", noop_event)
    kept = KeptVpn(session_id="ses-kn", run_id="run-1", backend=_Backend(), tunnel=_Tunnel(),
                   connected_at="2026-01-01T00:01:00+00:00")
    await keeper._teardown(kept, "the operator disconnected it")
    assert db.rows["ses-kn"].vpn_state["status"] == "connected"


@pytest.mark.parametrize("reconnect_works", [True, False])
async def test_adoption_waits_for_an_operator_reconnect_of_the_kept_tunnel(monkeypatch, reconnect_works):
    db = _FakeDb({"ses-ad": {"status": "connected", "kept": True, "profile_id": "vpn-1"}})
    db.install(monkeypatch)
    monkeypatch.setattr(run_vpn, "WATCH_INTERVAL", 60.0)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    async def noop_event(kept_obj, typ, text):
        pass

    monkeypatch.setattr(keeper, "_event", noop_event)
    reconnecting, finish = asyncio.Event(), asyncio.Event()
    health_checks = 0

    async def slow_reconnect():
        reconnecting.set()
        await finish.wait()
        if not reconnect_works:
            raise VpnError("handshake timed out")

    async def healthy():
        nonlocal health_checks
        health_checks += 1
        return reconnect_works, ""

    tunnel = _Tunnel(reconnect_fn=slow_reconnect, healthy_fn=healthy)
    backend = _Backend()
    keeper._kept["ses-ad"] = KeptVpn(session_id="ses-ad", run_id="run-1", backend=backend, tunnel=tunnel)
    runner = _Runner("ses-ad", "run-2", tunnel)
    runner._vpn = None
    try:
        recover = asyncio.create_task(keeper.reconnect("ses-ad"))
        await reconnecting.wait()
        adopt = asyncio.create_task(runner._adopt_kept_vpn())
        await asyncio.sleep(0.02)
        assert health_checks == 0

        finish.set()
        await asyncio.wait_for(recover, timeout=1.0)
        assert await asyncio.wait_for(adopt, timeout=1.0) is reconnect_works
        assert health_checks == 1
        assert runner._vpn_connected() is reconnect_works
        assert backend.closed == (0 if reconnect_works else 1)
        assert db.rows["ses-ad"].vpn_state["status"] == ("connected" if reconnect_works else "disconnected")
    finally:
        for task in runner._listener_tasks:
            task.cancel()


async def test_a_failed_connected_save_is_retried_while_the_tunnel_is_up(monkeypatch):
    db = _FakeDb({"ses-live": {"status": "disconnected", "kept": False}})
    db.install(monkeypatch)
    monkeypatch.setattr(run_vpn, "WATCH_INTERVAL", 0.01)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    async def healthy():
        return True, ""

    class _ConnectingTunnel(_Tunnel):
        def __init__(self, backend, spec):
            super().__init__(healthy_fn=healthy)
            self.notes = []

        async def connect(self):
            self.status = "connected"

    monkeypatch.setattr(run_vpn, "VpnTunnel", _ConnectingTunnel)
    runner = _Runner("ses-live", "run-1", _Tunnel())
    runner._vpn = None
    runner.backend.supports_vpn = True
    db.fail_updates = 3
    try:
        await runner._connect_vpn()
        assert db.rows["ses-live"].vpn_state["status"] == "disconnected"
        await asyncio.sleep(0.2)
        assert db.rows["ses-live"].vpn_state["status"] == "connected"
        assert db.update_calls == 4
    finally:
        for task in runner._listener_tasks:
            task.cancel()
