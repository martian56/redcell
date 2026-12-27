import asyncio
import json

from redcell_core.bus import vpn_control_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import opshell
from redcell_core.engine import vpn_keeper as keeper_mod
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.run import vpn as run_vpn
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.vpn import VpnTunnel
from redcell_core.engine.vpn_keeper import KeptVpn, VpnKeeper
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo
from test_vpn_runner import FakeBackend, _Bus, _capture, _cleanup, _seed_session
from test_vpn_tunnel import _ovpn_spec


class TrackedBackend(FakeBackend):
    name = "redcell-exec-kept"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.closed = 0

    async def close(self):
        self.closed += 1


def _fast(monkeypatch):
    orig = VpnTunnel.__init__

    def fast_init(self, *a, **k):
        k.setdefault("poll", 0.0)
        orig(self, *a, **k)

    monkeypatch.setattr(VpnTunnel, "__init__", fast_init)
    monkeypatch.setattr(keeper_mod, "WATCH_INTERVAL", 0.02)
    monkeypatch.setattr(keeper_mod, "RECONNECT_BACKOFF", (0.0, 0.0, 0.0))


async def _connected_tunnel(backend):
    t = VpnTunnel(backend, _ovpn_spec(), poll=0.0)
    await t.connect()
    return t


def _forever():
    return asyncio.create_task(asyncio.sleep(3600))


async def _state(sid):
    async with session_scope() as s:
        return (await sessions_repo.get(s, sid)).vpn_state


async def test_keeper_holds_the_tunnel_until_the_last_shell_closes(monkeypatch):
    _fast(monkeypatch)
    sid, rid, vid = await _seed_session()
    backend = TrackedBackend()
    keeper = VpnKeeper(_Bus())
    shell = _forever()
    try:
        tunnel = await _connected_tunnel(backend)
        await keeper.keep(KeptVpn(session_id=sid, run_id=rid, backend=backend, tunnel=tunnel, tasks=[shell]))
        state = await _state(sid)
        assert state["status"] == "connected" and state["kept"] is True and state["tunnel_ip"] == "10.10.14.7"
        await asyncio.sleep(0.08)
        assert sid in keeper.kept_session_ids() and backend.closed == 0
        backend.alive = False
        for _ in range(50):
            await asyncio.sleep(0.02)
            if backend.alive:
                break
        assert backend.alive, "a dropped kept tunnel is reconnected"
        shell.cancel()
        for _ in range(100):
            await asyncio.sleep(0.02)
            state = await _state(sid)
            if backend.closed and state["status"] == "disconnected":
                break
        assert sid not in keeper.kept_session_ids()
        assert backend.closed == 1
        assert state["status"] == "disconnected" and state["kept"] is False
        assert any("rm -rf /run/rcvpn" in sc for sc in backend.scripts)
    finally:
        shell.cancel()
        await _cleanup(sid, rid, vid)


async def test_operator_disconnect_over_the_bus_releases_the_kept_tunnel(monkeypatch):
    _fast(monkeypatch)
    sid, rid, vid = await _seed_session()
    backend = TrackedBackend()

    class Bus(_Bus):
        async def subscribe(self, channel):
            assert channel == vpn_control_channel()
            await asyncio.sleep(0.05)
            yield json.dumps({"sessionId": sid, "action": "disconnect", "reason": "the operator disconnected it"})
            await asyncio.sleep(3600)

    keeper = VpnKeeper(Bus())
    shell = _forever()
    try:
        await keeper.keep(KeptVpn(session_id=sid, run_id=rid, backend=backend,
                                  tunnel=await _connected_tunnel(backend), tasks=[shell]))
        for _ in range(100):
            await asyncio.sleep(0.02)
            if (await _state(sid))["status"] == "disconnected":
                break
        assert sid not in keeper.kept_session_ids()
        assert shell.cancelled() and backend.closed == 1
        assert (await _state(sid))["status"] == "disconnected"
    finally:
        if keeper._control:
            keeper._control.cancel()
        await _cleanup(sid, rid, vid)


async def test_run_end_hands_over_open_shells_and_the_next_run_reuses_the_tunnel(monkeypatch):
    _fast(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    sid, rid, vid = await _seed_session()
    backend = TrackedBackend()
    r = LiveRunner(_Bus(), rid)
    r.session_id, r.backend = sid, backend
    seen = _capture(r)
    shell = _forever()
    try:
        async with session_scope() as s:
            await r._load_vpn(s, await sessions_repo.get(s, sid), None)
        await r._connect_vpn()
        assert await r._hand_over_vpn() is False
        r._vpn_tasks().append(shell)
        assert await r._hand_over_vpn() is True
        assert r._vpn is None and sid in keeper.kept_session_ids()
        assert (await _state(sid))["kept"] is True

        r2 = LiveRunner(_Bus(), rid)
        r2.session_id = sid
        r2.backend = TrackedBackend()
        seen2 = _capture(r2)
        async with session_scope() as s:
            await r2._load_vpn(s, await sessions_repo.get(s, sid), None)
        assert await r2._adopt_kept_vpn() is True
        assert r2.backend is backend and r2._vpn_connected() and r2._vpn_callback_host() == "10.10.14.7"
        assert r2._vpn_tasks() == [shell]
        assert sid not in keeper.kept_session_ids()
        assert any("reusing the VPN tunnel kept from the previous run" in t for _, _, t in seen2)
        assert (await _state(sid))["kept"] is False
        await r2._disconnect_vpn()
        await asyncio.sleep(0)
        assert shell.cancelled()
        assert any(s_ == "vpn" for s_, _, _ in seen)
    finally:
        shell.cancel()
        for t in r._listener_tasks:
            t.cancel()
        for kept in list(keeper._kept.values()):
            keeper.take(kept.session_id)
        await _cleanup(sid, rid, vid)


async def test_a_kept_tunnel_for_another_profile_is_torn_down_not_reused(monkeypatch):
    _fast(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    sid, rid, vid = await _seed_session()
    old = TrackedBackend()
    shell = _forever()
    try:
        tunnel = await _connected_tunnel(old)
        tunnel.spec.profile_id = "vpn-other"
        await keeper.keep(KeptVpn(session_id=sid, run_id=rid, backend=old, tunnel=tunnel, tasks=[shell]))
        r = LiveRunner(_Bus(), rid)
        r.session_id, r.backend = sid, TrackedBackend()
        _capture(r)
        async with session_scope() as s:
            await r._load_vpn(s, await sessions_repo.get(s, sid), None)
        assert await r._adopt_kept_vpn() is False
        assert old.closed == 1 and shell.cancelled()
        assert r.backend is not old
    finally:
        await _cleanup(sid, rid, vid)


async def test_operator_disconnect_during_a_run_blocks_commands_and_says_so(monkeypatch):
    _fast(monkeypatch)
    sid, rid, vid = await _seed_session()
    backend = TrackedBackend()
    r = LiveRunner(_Bus(), rid)
    r.session_id, r.backend = sid, backend
    _capture(r)
    shell = _forever()
    try:
        async with session_scope() as s:
            await r._load_vpn(s, await sessions_repo.get(s, sid), None)
        await r._connect_vpn()
        r._vpn_tasks().append(shell)
        await r._vpn_operator_disconnect()
        await asyncio.sleep(0)
        assert shell.cancelled() and r._vpn is None
        assert (await _state(sid))["status"] == "disconnected"
        res = await r._exec("nmap 10.10.10.40")
        assert res.exit_code == 1 and "not connected" in res.output
        async with session_scope() as s:
            chat = await chat_repo.list_for_run(s, rid)
        assert chat and "disconnected from the session header" in chat[-1].text
        assert await r._hand_over_vpn() is False
    finally:
        for t in r._listener_tasks:
            t.cancel()
        await _cleanup(sid, rid, vid)


async def test_operator_terminal_opens_in_the_session_vpn_container(monkeypatch):
    sid, rid, vid = await _seed_session()
    built = {}

    class Probe:
        vpn = "openvpn"
        kind = "local-docker"

        async def run(self, cmd, on_output=None):
            return ExecResult(0, "rc-vpn-shell\n")

    def fake_build(cfg, **kw):
        built.update(kw)
        return Probe()

    from redcell_core.engine import execution
    monkeypatch.setattr(execution, "build_backend", fake_build)
    monkeypatch.setattr(settings, "run_mode", "live")
    try:
        async with session_scope() as s:
            sh = await shells_repo.create(s, {"session_id": sid, "kind": "operator", "label": "op",
                                              "status": "running", "pty": True})
        assert await opshell._vpn_session_backend(sh.id, opshell.ExecutionSettings()) is None
        async with session_scope() as s:
            await sessions_repo.update(s, sid, {"vpn_state": {"status": "connected", "kind": "openvpn",
                                                              "profile_id": vid}})
        backend = await opshell._vpn_session_backend(sh.id, opshell.ExecutionSettings())
        assert isinstance(backend, Probe)
        assert built["name"] == f"redcell-exec-{sid[:12]}" and built["vpn"] == "openvpn" and built["server"] is None
    finally:
        monkeypatch.setattr(settings, "run_mode", "sim")
        await _cleanup(sid, rid, vid)


async def test_a_full_run_keeps_its_container_for_an_open_shell_and_the_next_run_skips_start(monkeypatch):
    from redcell_core.bus import Bus
    from redcell_core.repositories import runs as runs_repo
    _fast(monkeypatch)
    keeper = VpnKeeper(_Bus())
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)
    shell = _forever()

    async def orchestrate(self):
        self._vpn_tasks().append(shell)

    monkeypatch.setattr(LiveRunner, "_orchestrate", orchestrate)
    sid, rid, vid = await _seed_session()
    settings.checkpoint_enabled = False
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    first = TrackedBackend()
    try:
        r = LiveRunner(bus, rid)
        r.backend = first
        await asyncio.wait_for(r.run(), timeout=60)
        assert first.started and first.closed == 0
        assert sid in keeper.kept_session_ids()
        async with session_scope() as s:
            run2 = await runs_repo.create(s, {"session_id": sid, "name": "r2", "status": "running",
                                              "phase": "Recon", "model": "m"})
        second = TrackedBackend()
        r2 = LiveRunner(bus, run2.id)
        r2.backend = second
        await asyncio.wait_for(r2.run(), timeout=60)
        assert second.started is False
        assert sid in keeper.kept_session_ids()
        assert keeper.get(sid).backend is first and keeper.get(sid).run_id == run2.id
        assert sum(1 for sc in first.scripts if "openvpn --config" in sc) == 1
        assert await keeper.release(sid, "test over")
        assert first.closed == 1
    finally:
        shell.cancel()
        for kept in list(keeper._kept.values()):
            keeper.take(kept.session_id)
        await _cleanup(sid, rid, vid)


async def test_worker_startup_marks_kept_tunnels_from_a_dead_worker_disconnected():
    from redcell_core.engine.live import reconcile_live_connections
    sid, rid, vid = await _seed_session()
    try:
        async with session_scope() as s:
            await sessions_repo.update(s, sid, {"vpn_state": {"status": "connected", "kept": True,
                                                              "profile_id": vid, "tunnel_ip": "10.66.0.2"}})
        await reconcile_live_connections()
        state = await _state(sid)
        assert state["status"] == "disconnected" and state["kept"] is False
    finally:
        await _cleanup(sid, rid, vid)
