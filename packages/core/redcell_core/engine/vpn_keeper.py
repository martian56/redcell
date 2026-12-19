from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from ..bus import vpn_control_channel
from ..db import session_scope
from ..logs import get_logger
from ..repositories import ids
from ..repositories import sessions as sessions_repo
from ..repositories import vpn_profiles as vpn_repo
from .vpn import VpnError, VpnTunnel

WATCH_INTERVAL = 15.0
RECONNECT_BACKOFF = (5.0, 15.0, 30.0)

_log = get_logger("engine.vpn")


async def persist_vpn_state(session_id: str, run_id: str | None, state: dict[str, Any]) -> None:
    state = {**state, "run_id": run_id, "updated_at": ids.now_iso()}
    try:
        async with session_scope() as s:
            await sessions_repo.update(s, session_id, {"vpn_state": state})
            if state.get("profile_id") and state.get("status") in ("connected", "failed"):
                await vpn_repo.record_status(s, state["profile_id"], status=state["status"],
                                             error=state.get("error"), tunnel_ip=state.get("tunnel_ip"),
                                             routes=state.get("routes") or None)
    except Exception:
        _log.exception("could not save the VPN state for session %s", session_id)


@dataclass
class KeptVpn:
    session_id: str
    run_id: str
    backend: Any
    tunnel: VpnTunnel
    tasks: list[asyncio.Task] = field(default_factory=list)
    watcher: asyncio.Task | None = None

    def open_tasks(self) -> list[asyncio.Task]:
        return [t for t in self.tasks if not t.done()]


class VpnKeeper:
    def __init__(self, bus) -> None:
        self.bus = bus
        self._kept: dict[str, KeptVpn] = {}
        self._control: asyncio.Task | None = None
        self._locks: dict[str, asyncio.Lock] = {}

    def kept_session_ids(self) -> set[str]:
        return set(self._kept)

    def get(self, session_id: str) -> KeptVpn | None:
        return self._kept.get(session_id)

    def _lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    async def keep(self, kept: KeptVpn) -> None:
        old = self._kept.pop(kept.session_id, None)
        if old is not None and old is not kept:
            await self._teardown(old, "replaced by a newer tunnel")
        self._kept[kept.session_id] = kept
        kept.watcher = asyncio.create_task(self._watch(kept))
        self._ensure_control()
        await self._save(kept)
        n = len(kept.open_tasks())
        await self._event(kept, "net", f"VPN kept up after the run: {n} shell or listener "
                                       f"{'is' if n == 1 else 'are'} still open on {kept.tunnel.tunnel_ip}. "
                                       "Disconnect it from the session header when you are done.")

    def take(self, session_id: str) -> KeptVpn | None:
        kept = self._kept.pop(session_id, None)
        if kept is not None and kept.watcher is not None:
            kept.watcher.cancel()
            kept.watcher = None
        return kept

    async def release(self, session_id: str, reason: str) -> bool:
        kept = self.take(session_id)
        if kept is None:
            return False
        await self._teardown(kept, reason)
        return True

    async def discard(self, kept: KeptVpn, reason: str) -> None:
        if self._kept.get(kept.session_id) is kept:
            self.take(kept.session_id)
        await self._teardown(kept, reason)

    async def reconnect(self, session_id: str) -> bool:
        kept = self._kept.get(session_id)
        if kept is None:
            return False
        await self._recover(kept, "operator asked to reconnect", attempts=1)
        return True

    async def _teardown(self, kept: KeptVpn, reason: str) -> None:
        if kept.watcher is not None:
            kept.watcher.cancel()
            kept.watcher = None
        for t in kept.tasks:
            t.cancel()
        for t in kept.tasks:
            try:
                await t
            except BaseException:
                pass
        try:
            await kept.tunnel.disconnect()
        except Exception:
            _log.warning("could not stop the kept VPN for session %s", kept.session_id)
        try:
            await kept.backend.close()
        except Exception:
            _log.warning("could not close the kept container for session %s", kept.session_id)
        state = kept.tunnel.state()
        state["status"] = "disconnected"
        state["kept"] = False
        await persist_vpn_state(kept.session_id, kept.run_id, state)
        await self._event(kept, "net", f"VPN disconnected: {reason}")

    async def _save(self, kept: KeptVpn) -> None:
        await persist_vpn_state(kept.session_id, kept.run_id, {**kept.tunnel.state(), "kept": True})

    async def _event(self, kept: KeptVpn, typ: str, text: str) -> None:
        from .. import events as events_bus
        try:
            await events_bus.emit(self.bus, kept.run_id, "vpn", typ, text)
        except Exception:
            _log.warning("could not record a VPN event for session %s", kept.session_id)

    async def _watch(self, kept: KeptVpn) -> None:
        while True:
            await asyncio.sleep(WATCH_INTERVAL)
            if not kept.open_tasks():
                if self._kept.get(kept.session_id) is kept:
                    self._kept.pop(kept.session_id, None)
                    kept.watcher = None
                    await self._teardown(kept, "the last shell or listener on the tunnel closed")
                return
            if kept.tunnel.status not in ("connected", "reconnecting"):
                continue
            try:
                ok, reason = await kept.tunnel.healthy()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                ok, reason = False, f"health check failed: {exc}"
            if not ok:
                await self._recover(kept, reason, attempts=len(RECONNECT_BACKOFF))

    async def _recover(self, kept: KeptVpn, reason: str, attempts: int) -> None:
        async with self._lock(kept.session_id):
            kept.tunnel.status = "reconnecting"
            kept.tunnel.error = reason
            await self._save(kept)
            await self._event(kept, "steer", f"VPN tunnel dropped ({reason}); reconnecting")
            last = reason
            for attempt in range(attempts):
                if attempt:
                    await asyncio.sleep(RECONNECT_BACKOFF[attempt - 1])
                try:
                    await kept.tunnel.reconnect()
                except VpnError as exc:
                    last = str(exc)
                    continue
                except Exception as exc:
                    last = f"reconnect failed: {exc}"
                    continue
                await self._save(kept)
                await self._event(kept, "net", f"VPN reconnected: tunnel address {kept.tunnel.tunnel_ip}")
                return
            kept.tunnel.status = "failed"
            kept.tunnel.error = last
            await self._save(kept)
            await self._event(kept, "steer", f"VPN reconnect failed: {last}")

    def _ensure_control(self) -> None:
        if self._control is None or self._control.done():
            self._control = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        try:
            async for raw in self.bus.subscribe(vpn_control_channel()):
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                sid = str(msg.get("sessionId") or "")
                action = msg.get("action")
                if not sid:
                    continue
                if action == "disconnect":
                    await self.release(sid, str(msg.get("reason") or "the operator disconnected it"))
                elif action == "reconnect":
                    await self.reconnect(sid)
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.exception("VPN control listener stopped")


_keeper: VpnKeeper | None = None


def get_vpn_keeper() -> VpnKeeper:
    global _keeper
    if _keeper is None:
        from ..bus import bus
        _keeper = VpnKeeper(bus)
    return _keeper
