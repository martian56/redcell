from __future__ import annotations

import asyncio
import re
from typing import Any

from ...logs import get_logger
from ...repositories import ids
from ..execution import ExecResult
from ..vpn import VpnError, VpnSpec, VpnTunnel
from ..vpn_keeper import KeptVpn, get_vpn_keeper, persist_vpn_state

WATCH_INTERVAL = 15.0
GATE_WAIT = 90.0
RECONNECT_BACKOFF = (5.0, 15.0, 30.0)
BRIDGE_CLOSE_WAIT = 5.0

_TAMPER = re.compile(
    r"\b(?:pkill|killall)\b[^;&|\n]*\b(?:openvpn|wireguard-go)\b"
    r"|\bwg-quick\s+(?:down|up)\b"
    r"|\bwg\s+(?:set|setconf|addconf|syncconf|showconf)\b"
    r"|\bwg\s+show\b[^;&|\n]*\b(?:private-key|preshared-keys)\b"
    r"|\bip\s+(?:-\d\s+)?link\s+(?:del|delete|set)\s+(?:dev\s+)?rc(?:vpn|wg)0\b"
    r"|\bip\s+(?:-\d\s+)?route\s+(?:flush|del|delete|replace|change)\b"
    r"|\bip\s+(?:-\d\s+)?rule\s+(?:del|delete|flush)\b"
    r"|/run/rcvpn\b",
    re.IGNORECASE,
)

VPN_BLOCK_NOTE = ("[REDCELL] blocked: this command would stop or reroute the session VPN. REDCELL manages the "
                  "tunnel; leave the VPN client, its interface, the routes and /run/rcvpn alone.")


class VpnMixin:
    _vpn: VpnTunnel | None = None
    _vpn_spec: VpnSpec | None = None
    _vpn_missing: str | None = None
    _vpn_skipped = False
    _vpn_operator_off = False
    _vpn_state_unsaved = False
    _vpn_connected_at: str | None = None
    _vpn_teardown: asyncio.Task | None = None

    def _lost_ownership(self) -> bool:
        return False

    def _vpn_tasks(self) -> list[asyncio.Task]:
        tasks = getattr(self, "_vpn_shell_tasks", None)
        if tasks is None:
            tasks = self._vpn_shell_tasks = []
        return tasks

    async def _drop_own_bridges(self) -> None:
        kept = get_vpn_keeper().get(self.session_id)
        handed_over = kept.tasks if kept is not None and kept.run_id == self.run_id else []
        bridges = [t for t in self._vpn_tasks() if not t.done() and t not in handed_over]
        for t in bridges:
            t.cancel()
        if not bridges:
            return
        _, pending = await asyncio.wait(bridges, timeout=BRIDGE_CLOSE_WAIT)
        if pending:
            get_logger("engine.vpn").warning("%d shell bridges of run %s did not close in time",
                                             len(pending), self.run_id)

    def _vpn_event(self) -> asyncio.Event:
        event = getattr(self, "_vpn_ready_event", None)
        if event is None:
            event = self._vpn_ready_event = asyncio.Event()
        return event

    def _vpn_lock(self) -> asyncio.Lock:
        lock = getattr(self, "_vpn_recover_lock", None)
        if lock is None:
            lock = self._vpn_recover_lock = asyncio.Lock()
        return lock

    def _vpn_stop_event(self) -> asyncio.Event:
        event = getattr(self, "_vpn_stop_evt", None)
        if event is None:
            event = self._vpn_stop_evt = asyncio.Event()
        return event

    def _vpn_connected(self) -> bool:
        return self._vpn is not None and self._vpn.status == "connected"

    def _vpn_callback_host(self) -> str | None:
        if self._vpn is not None and self._vpn.tunnel_ip:
            return self._vpn.tunnel_ip
        return None

    async def _save_vpn_state(self, state: dict[str, Any]) -> bool:
        if state.get("status") != "disconnected":
            saved = await persist_vpn_state(self.session_id, self.run_id, {**state, "kept": False})
            self._vpn_state_unsaved = not saved
            if saved:
                get_vpn_keeper().clear_pending_disconnect(self.session_id)
            return saved
        return await persist_vpn_state(
            self.session_id,
            self.run_id,
            {**state, "kept": False},
            only_if_not_newer_than=state.get("updated_at"),
            connected_at=self._vpn_connected_at,
        )

    async def _adopt_kept_vpn(self) -> bool:
        keeper = get_vpn_keeper()
        kept = keeper.take(self.session_id)
        if kept is None:
            return False
        spec = self._vpn_spec
        same = (spec is not None and not self._vpn_missing and kept.tunnel.spec.profile_id == spec.profile_id
                and getattr(kept.backend, "name", None) == getattr(self.backend, "name", None)
                and type(kept.backend) is type(self.backend)
                and not getattr(kept.backend, "mounts", None) and not getattr(self.backend, "mounts", None))
        if not same:
            await keeper.discard(kept, "the session's VPN or execution server changed, or the run mounts a source folder")
            return False
        try:
            async with keeper.session_lock(self.session_id):
                ok, _ = await kept.tunnel.healthy()
                if ok:
                    kept.tunnel.status = "connected"
                    kept.tunnel.error = None
                else:
                    await kept.tunnel.reconnect()
        except Exception as exc:
            await keeper.discard(kept, f"the kept tunnel could not be reused: {exc}")
            return False
        kept.tunnel.spec = spec
        self.backend = kept.backend
        self._vpn_stop_event().clear()
        self._vpn = kept.tunnel
        self._vpn_connected_at = ids.now_iso()
        self._vpn_tasks().extend(kept.open_tasks())
        self._vpn_event().set()
        keeper.clear_pending_disconnect(self.session_id)
        await self._save_vpn_state(self._vpn.state())
        await self._event("vpn", "net", f"reusing the VPN tunnel kept from the previous run: tunnel address "
                                        f"{self._vpn.tunnel_ip}, {len(self._vpn_tasks())} shell or listener open")
        self._listener_tasks.append(asyncio.create_task(self._vpn_watch()))
        return True

    async def _hand_over_vpn(self) -> bool:
        if self._vpn_operator_off:
            return False
        if self._vpn is None or self._vpn.status not in ("connected", "reconnecting"):
            return False
        if not any(not t.done() for t in self._vpn_tasks()):
            return False
        self._vpn_stop_event().set()
        async with self._vpn_lock():
            tunnel = self._vpn
            if tunnel is None or tunnel.status not in ("connected", "reconnecting"):
                return False
            open_tasks = [t for t in self._vpn_tasks() if not t.done()]
            if not open_tasks:
                return False
            self._vpn = None
            self._vpn_event().clear()
        await get_vpn_keeper().keep(KeptVpn(session_id=self.session_id, run_id=self.run_id, backend=self.backend,
                                            tunnel=tunnel, tasks=open_tasks))
        return True

    async def _vpn_operator_disconnect(self) -> None:
        if self._vpn is None or self._vpn_operator_off:
            return
        self._vpn_operator_off = True
        await self._disconnect_vpn("the operator disconnected it")
        try:
            await self._message_operator(
                "The VPN was disconnected from the session header. Tool commands are blocked for the rest of "
                "this run so no traffic leaves outside the tunnel. Start a new run to connect it again.")
        except Exception:
            get_logger("engine.vpn").warning("could not post the VPN disconnect to chat for run %s", self.run_id)

    async def _connect_vpn(self) -> None:
        if self._vpn_missing:
            raise VpnError(self._vpn_missing)
        spec = self._vpn_spec
        if spec is None:
            return
        if not getattr(self.backend, "supports_vpn", False):
            if getattr(self.backend, "kind", "") == "sim":
                self._vpn_skipped = True
                await self._event("vpn", "net", f"simulation mode: the VPN profile {spec.name} was not connected")
                return
            raise VpnError("This execution backend cannot run a VPN client.")
        tunnel = VpnTunnel(self.backend, spec)
        await self._save_vpn_state({**tunnel.state(), "status": "connecting"})
        await self._event("vpn", "net", f"connecting {spec.label} profile {spec.name} inside the Kali container")
        try:
            await tunnel.connect()
        except Exception as exc:
            if not isinstance(exc, VpnError):
                tunnel.status = "failed"
                tunnel.error = f"The VPN could not start: {exc}"
            state = tunnel.state()
            try:
                await tunnel.disconnect()
            except Exception:
                pass
            await self._save_vpn_state(state)
            if isinstance(exc, VpnError):
                raise
            raise VpnError(tunnel.error) from exc
        self._vpn_stop_event().clear()
        self._vpn = tunnel
        self._vpn_connected_at = ids.now_iso()
        self._vpn_event().set()
        get_vpn_keeper().clear_pending_disconnect(self.session_id)
        await self._save_vpn_state(tunnel.state())
        await self._event("vpn", "net", self._vpn_connected_line())
        for note in tunnel.notes:
            await self._event("vpn", "steer", note)
        self._listener_tasks.append(asyncio.create_task(self._vpn_watch()))

    def _vpn_connected_line(self) -> str:
        t = self._vpn
        routes = ", ".join(t.routes[:8]) if t.routes else "none"
        return (f"VPN connected: {t.spec.label} on {t.interface}, tunnel address {t.tunnel_ip}, "
                f"routes {routes}")

    async def _vpn_watch(self) -> None:
        while True:
            await asyncio.sleep(WATCH_INTERVAL)
            if self._vpn is None or self._vpn.status != "connected":
                continue
            if self._vpn_state_unsaved:
                await self._retry_vpn_save()
                if self._vpn is None:
                    continue
            try:
                ok, reason = await self._vpn.healthy()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                ok, reason = False, f"health check failed: {exc}"
            if not ok:
                await self._vpn_recover(reason)

    async def _retry_vpn_save(self) -> None:
        async with self._vpn_lock():
            if self._vpn_connected() and not self._vpn_stop_event().is_set():
                await self._save_vpn_state(self._vpn.state())

    async def _vpn_recover(self, reason: str, manual: bool = False) -> dict[str, Any]:
        tunnel = self._vpn
        if tunnel is None:
            if self._vpn_spec is not None and self._vpn_skipped:
                return {"ok": False, "error": "simulation mode has no VPN"}
            return {"ok": False, "error": "this run has no VPN"}
        stop = self._vpn_stop_event()
        async with self._vpn_lock():
            if self._vpn is not tunnel or stop.is_set():
                return {"ok": False, "error": "this run has no VPN"}
            if not manual and tunnel.status == "connected":
                ok, _ = await tunnel.healthy()
                if self._vpn is not tunnel or stop.is_set():
                    return {"ok": False, "error": "this run has no VPN"}
                if ok:
                    return {"ok": True}
            self._vpn_event().clear()
            tunnel.status = "reconnecting"
            tunnel.error = reason
            await self._save_vpn_state(tunnel.state())
            lead = "Reconnecting the VPN on operator request" if manual else f"VPN tunnel dropped ({reason})"
            await self._event("vpn", "steer", f"{lead}; tool commands are on hold until it is back")
            previous_ip = tunnel.tunnel_ip
            last_error = reason
            attempts = 1 if manual else len(RECONNECT_BACKOFF)
            for attempt in range(attempts):
                if self._vpn is not tunnel or stop.is_set():
                    return {"ok": False, "error": "this run has no VPN"}
                if attempt:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=RECONNECT_BACKOFF[attempt - 1])
                        return {"ok": False, "error": "this run has no VPN"}
                    except TimeoutError:
                        pass
                    if self._vpn is not tunnel or stop.is_set():
                        return {"ok": False, "error": "this run has no VPN"}
                try:
                    await tunnel.reconnect()
                except VpnError as exc:
                    last_error = str(exc)
                    if self._vpn is not tunnel or stop.is_set():
                        return {"ok": False, "error": "this run has no VPN"}
                    tunnel.status = "reconnecting"
                    continue
                except Exception as exc:
                    last_error = f"reconnect failed: {exc}"
                    if self._vpn is not tunnel or stop.is_set():
                        return {"ok": False, "error": "this run has no VPN"}
                    tunnel.status = "reconnecting"
                    continue
                if self._vpn is not tunnel or stop.is_set():
                    return {"ok": False, "error": "this run has no VPN"}
                self._vpn_event().set()
                await self._save_vpn_state(tunnel.state())
                line = f"VPN reconnected: tunnel address {tunnel.tunnel_ip}"
                if previous_ip and previous_ip != tunnel.tunnel_ip:
                    line += (f" (was {previous_ip}; payloads built for the old address will not call back, "
                             "open a new listener)")
                await self._event("vpn", "net", line)
                return {"ok": True, "tunnelIp": tunnel.tunnel_ip}
            if self._vpn is not tunnel or stop.is_set():
                return {"ok": False, "error": "this run has no VPN"}
            tunnel.status = "failed"
            tunnel.error = last_error
            await self._save_vpn_state(tunnel.state())
            await self._event("vpn", "steer", f"VPN reconnect failed: {last_error}")
            try:
                await self._message_operator(
                    "The VPN tunnel dropped and could not be reconnected. "
                    f"{last_error} Tool commands stay blocked so no traffic leaves outside the tunnel. "
                    "Use Reconnect next to the VPN status in the session header, or stop the run.")
            except Exception:
                get_logger("engine.vpn").warning("could not post the VPN failure to chat for run %s", self.run_id)
            return {"ok": False, "error": last_error}

    async def _vpn_gate(self, command: str) -> ExecResult | None:
        if self._vpn_spec is None or self._vpn_skipped:
            return None
        if _TAMPER.search(command or ""):
            await self._event("vpn", "steer", "blocked a command that would stop or reroute the VPN")
            return ExecResult(exit_code=1, output=VPN_BLOCK_NOTE)
        if self._vpn is None:
            return ExecResult(exit_code=1, output="[REDCELL] the VPN is not connected; the command was not run.")
        if self._vpn_event().is_set():
            return None
        try:
            await asyncio.wait_for(self._vpn_event().wait(), timeout=GATE_WAIT)
            return None
        except TimeoutError:
            return ExecResult(exit_code=1, output=(
                "[REDCELL] the VPN tunnel is down, so this command was not run and no traffic left outside "
                "the tunnel. Wait for it to reconnect or ask the operator to reconnect it."))

    async def _disconnect_vpn(self, reason: str = "the run ended") -> None:
        if self._lost_ownership():
            return
        task = self._vpn_teardown
        if task is None or task.done():
            if self._vpn is None:
                return
            task = self._vpn_teardown = asyncio.create_task(self._teardown_vpn(reason))
        await asyncio.shield(task)

    async def _teardown_vpn(self, reason: str) -> None:
        if self._lost_ownership():
            return
        self._vpn_stop_event().set()
        self._vpn_event().clear()
        async with self._vpn_lock():
            if self._lost_ownership():
                return
            tunnel = self._vpn
            if tunnel is None:
                return
            disconnected_at = ids.now_iso()
            self._vpn = None
            self._vpn_event().clear()
            for t in self._vpn_tasks():
                t.cancel()
            if self._lost_ownership():
                return
            try:
                if isinstance(tunnel, VpnTunnel):
                    await tunnel.disconnect(should_abort=self._lost_ownership)
                else:
                    await tunnel.disconnect()
            except Exception:
                get_logger("engine.vpn").warning("could not stop the VPN cleanly for run %s", self.run_id)
            if self._lost_ownership():
                return
            state = tunnel.state()
            state["status"] = "disconnected"
            state["updated_at"] = disconnected_at
            saved = await self._save_vpn_state(state)
            if saved is False and not self._lost_ownership():
                get_vpn_keeper().queue_disconnect_save(
                    self.session_id,
                    self.run_id,
                    {**state, "kept": False},
                    disconnected_at=disconnected_at,
                    connected_at=self._vpn_connected_at,
                )
        if self._lost_ownership():
            return
        try:
            await self._event("vpn", "net", f"VPN disconnected: {reason}")
        except Exception:
            pass

    def _vpn_note(self) -> str | None:
        t = self._vpn
        if t is None or not t.tunnel_ip:
            return None
        routes = ", ".join(t.routes[:12]) if t.routes else "none"
        return (
            f"A VPN tunnel is connected inside the Kali container ({t.spec.label}, interface {t.interface}, "
            f"tunnel address {t.tunnel_ip}). Routes through it: {routes}. Targets in those ranges are reached "
            "directly through the tunnel. Reverse shells and payloads must call back to the tunnel address: "
            f"start_listener returns {t.tunnel_ip} as the callback host. Do not stop the VPN client, change "
            "routes or edit /etc/resolv.conf; REDCELL manages the tunnel and holds commands while it reconnects."
        )

    def _vpn_facts(self) -> dict[str, Any] | None:
        if self._vpn_spec is None:
            return None
        t = self._vpn
        if t is None:
            return {"profile": self._vpn_spec.name, "status": "not connected"}
        return {"profile": t.spec.name, "type": t.spec.kind, "status": t.status, "interface": t.interface,
                "tunnel_ip": t.tunnel_ip, "routes": t.routes}
