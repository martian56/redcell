from __future__ import annotations

import asyncio
import re
from typing import Any

from ...db import session_scope
from ...logs import get_logger
from ...repositories import ids
from ...repositories import sessions as sessions_repo
from ...repositories import vpn_profiles as vpn_repo
from ..execution import ExecResult
from ..vpn import VpnError, VpnSpec, VpnTunnel

WATCH_INTERVAL = 15.0
GATE_WAIT = 90.0
RECONNECT_BACKOFF = (5.0, 15.0, 30.0)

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

    def _vpn_connected(self) -> bool:
        return self._vpn is not None and self._vpn.status == "connected"

    def _vpn_callback_host(self) -> str | None:
        if self._vpn is not None and self._vpn.tunnel_ip:
            return self._vpn.tunnel_ip
        return None

    async def _save_vpn_state(self, state: dict[str, Any]) -> None:
        state = {**state, "run_id": self.run_id, "updated_at": ids.now_iso()}
        try:
            async with session_scope() as s:
                await sessions_repo.update(s, self.session_id, {"vpn_state": state})
                if state.get("profile_id") and state.get("status") in ("connected", "failed"):
                    await vpn_repo.record_status(s, state["profile_id"], status=state["status"],
                                                 error=state.get("error"), tunnel_ip=state.get("tunnel_ip"),
                                                 routes=state.get("routes") or None)
        except Exception:
            get_logger("engine.vpn").exception("could not save the VPN state for run %s", self.run_id)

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
        self._vpn = tunnel
        self._vpn_event().set()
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
            try:
                ok, reason = await self._vpn.healthy()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                ok, reason = False, f"health check failed: {exc}"
            if not ok:
                await self._vpn_recover(reason)

    async def _vpn_recover(self, reason: str, manual: bool = False) -> dict[str, Any]:
        tunnel = self._vpn
        if tunnel is None:
            if self._vpn_spec is not None and self._vpn_skipped:
                return {"ok": False, "error": "simulation mode has no VPN"}
            return {"ok": False, "error": "this run has no VPN"}
        async with self._vpn_lock():
            if not manual and tunnel.status == "connected":
                ok, _ = await tunnel.healthy()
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
                if attempt:
                    await asyncio.sleep(RECONNECT_BACKOFF[attempt - 1])
                try:
                    await tunnel.reconnect()
                except VpnError as exc:
                    last_error = str(exc)
                    tunnel.status = "reconnecting"
                    continue
                except Exception as exc:
                    last_error = f"reconnect failed: {exc}"
                    tunnel.status = "reconnecting"
                    continue
                self._vpn_event().set()
                await self._save_vpn_state(tunnel.state())
                line = f"VPN reconnected: tunnel address {tunnel.tunnel_ip}"
                if previous_ip and previous_ip != tunnel.tunnel_ip:
                    line += (f" (was {previous_ip}; payloads built for the old address will not call back, "
                             "open a new listener)")
                await self._event("vpn", "net", line)
                return {"ok": True, "tunnelIp": tunnel.tunnel_ip}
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

    async def _disconnect_vpn(self) -> None:
        tunnel = self._vpn
        if tunnel is None:
            return
        self._vpn = None
        self._vpn_event().clear()
        try:
            await tunnel.disconnect()
        except Exception:
            get_logger("engine.vpn").warning("could not stop the VPN cleanly for run %s", self.run_id)
        state = tunnel.state()
        state["status"] = "disconnected"
        await self._save_vpn_state(state)
        try:
            await self._event("vpn", "net", "VPN disconnected at the end of the run")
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
