import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from redcell_core.engine import vpn_keeper as keeper_mod
from redcell_core.engine.run import vpn as run_vpn
from redcell_core.engine.run.vpn import VpnMixin
from redcell_core.engine.vpn import VpnError
from redcell_core.engine.vpn_keeper import KeptVpn, VpnKeeper, persist_vpn_state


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

    def install(self, monkeypatch) -> None:
        db = self

        @asynccontextmanager
        async def fake_scope():
            yield object()

        async def fake_get(s, sid):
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
