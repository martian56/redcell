from __future__ import annotations

import asyncio
import datetime as dt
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
DISCONNECT_RETRY_INTERVAL = 5.0
RECONNECT_BACKOFF = (5.0, 15.0, 30.0)

_log = get_logger("engine.vpn")


def _parse_iso(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.UTC)
    return parsed


def _is_newer_state(current: dict[str, Any], cutoff: str, run_id: str | None, connected_at: str | None) -> bool:
    current_dt = _parse_iso(current.get("updated_at"))
    current_run = current.get("run_id")
    other_run = bool(run_id and current_run and current_run != run_id)
    connected_dt = _parse_iso(connected_at)
    if other_run and current_dt is not None and connected_dt is not None and current_dt >= connected_dt:
        return True
    cutoff_dt = _parse_iso(cutoff)
    if current_dt is not None and cutoff_dt is not None:
        if current_dt > cutoff_dt:
            return True
        if current_dt < cutoff_dt:
            return False
        return other_run
    current_updated = current.get("updated_at")
    return isinstance(current_updated, str) and current_updated > cutoff


async def persist_vpn_state(
    session_id: str,
    run_id: str | None,
    state: dict[str, Any],
    *,
    only_if_not_newer_than: str | None = None,
    connected_at: str | None = None,
) -> bool:
    payload = {**state, "run_id": run_id, "updated_at": ids.now_iso()}
    try:
        async with session_scope() as s:
            if only_if_not_newer_than is not None:
                row = await sessions_repo.get(s, session_id, for_update=True)
                if row is None:
                    return True
                current = row.vpn_state or {}
                if current.get("status") == "disconnected" and not current.get("kept"):
                    return True
                if _is_newer_state(current, only_if_not_newer_than, run_id, connected_at):
                    return True
            await sessions_repo.update(s, session_id, {"vpn_state": payload})
            if payload.get("profile_id") and payload.get("status") in ("connected", "failed"):
                await vpn_repo.record_status(
                    s,
                    payload["profile_id"],
                    status=payload["status"],
                    error=payload.get("error"),
                    tunnel_ip=payload.get("tunnel_ip"),
                    routes=payload.get("routes") or None,
                )
        return True
    except Exception:
        _log.exception("could not save the VPN state for session %s", session_id)
        return False


@dataclass
class PendingDisconnect:
    run_id: str | None
    state: dict[str, Any]
    disconnected_at: str
    connected_at: str | None = None


@dataclass
class KeptVpn:
    session_id: str
    run_id: str
    backend: Any
    tunnel: VpnTunnel
    tasks: list[asyncio.Task] = field(default_factory=list)
    watcher: asyncio.Task | None = None
    stopping: asyncio.Event = field(default_factory=asyncio.Event)
    connected_at: str = field(default_factory=lambda: ids.now_iso())

    def open_tasks(self) -> list[asyncio.Task]:
        return [t for t in self.tasks if not t.done()]


class VpnKeeper:
    def __init__(self, bus) -> None:
        self.bus = bus
        self._kept: dict[str, KeptVpn] = {}
        self._control: asyncio.Task | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self._pending_disconnects: dict[str, PendingDisconnect] = {}
        self._pending_task: asyncio.Task | None = None

    def kept_session_ids(self) -> set[str]:
        return set(self._kept)

    def get(self, session_id: str) -> KeptVpn | None:
        return self._kept.get(session_id)

    def _lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    def session_lock(self, session_id: str) -> asyncio.Lock:
        return self._lock(session_id)

    def clear_pending_disconnect(self, session_id: str) -> None:
        self._pending_disconnects.pop(session_id, None)

    def queue_disconnect_save(
        self,
        session_id: str,
        run_id: str | None,
        state: dict[str, Any],
        *,
        disconnected_at: str | None = None,
        connected_at: str | None = None,
    ) -> None:
        if session_id in self._kept:
            return
        when = disconnected_at or ids.now_iso()
        queued = self._pending_disconnects.get(session_id)
        if queued is not None:
            queued_at, new_at = _parse_iso(queued.disconnected_at), _parse_iso(when)
            if queued_at is not None and new_at is not None and queued_at > new_at:
                return
        self._pending_disconnects[session_id] = PendingDisconnect(
            run_id=run_id,
            state={**state, "status": "disconnected", "kept": False},
            disconnected_at=when,
            connected_at=connected_at,
        )
        self._ensure_pending_task()

    def _ensure_pending_task(self) -> None:
        if self._pending_task is None or self._pending_task.done():
            self._pending_task = asyncio.create_task(self._flush_pending_disconnects())

    async def flush_pending_disconnects_once(self) -> int:
        cleared = 0
        for session_id, pending in list(self._pending_disconnects.items()):
            async with self._lock(session_id):
                if self._pending_disconnects.get(session_id) is not pending:
                    continue
                if session_id in self._kept:
                    self._pending_disconnects.pop(session_id, None)
                    continue
                saved = await persist_vpn_state(
                    session_id,
                    pending.run_id,
                    pending.state,
                    only_if_not_newer_than=pending.disconnected_at,
                    connected_at=pending.connected_at,
                )
                if saved and self._pending_disconnects.get(session_id) is pending:
                    self._pending_disconnects.pop(session_id, None)
                    cleared += 1
        return cleared

    async def _flush_pending_disconnects(self) -> None:
        try:
            while self._pending_disconnects:
                await asyncio.sleep(DISCONNECT_RETRY_INTERVAL)
                await self.flush_pending_disconnects_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.exception("VPN disconnect state retry loop stopped")
        finally:
            if self._pending_task is asyncio.current_task():
                self._pending_task = None

    async def keep(self, kept: KeptVpn) -> None:
        self.clear_pending_disconnect(kept.session_id)
        old = self._kept.pop(kept.session_id, None)
        if old is not None and old is not kept:
            await self._teardown(old, "replaced by a newer tunnel")
        async with self._lock(kept.session_id):
            self.clear_pending_disconnect(kept.session_id)
            self._kept[kept.session_id] = kept
            await self._save(kept)
        kept.watcher = asyncio.create_task(self._watch(kept))
        self._ensure_control()
        n = len(kept.open_tasks())
        await self._event(kept, "net", f"VPN kept up after the run: {n} shell or listener "
                                       f"{'is' if n == 1 else 'are'} still open on {kept.tunnel.tunnel_ip}. "
                                       "Disconnect it from the session header when you are done.")

    def take(self, session_id: str) -> KeptVpn | None:
        kept = self._kept.pop(session_id, None)
        if kept is not None:
            kept.stopping.set()
            if kept.watcher is not None:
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
        kept.stopping.set()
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
        async with self._lock(kept.session_id):
            disconnected_at = ids.now_iso()
            try:
                await kept.tunnel.disconnect()
            except Exception:
                _log.warning("could not stop the kept VPN for session %s", kept.session_id)
            try:
                await kept.backend.close()
            except Exception:
                _log.warning("could not close the kept container for session %s", kept.session_id)
            if kept.session_id not in self._kept:
                state = kept.tunnel.state()
                state["status"] = "disconnected"
                state["kept"] = False
                saved = await persist_vpn_state(
                    kept.session_id,
                    kept.run_id,
                    state,
                    only_if_not_newer_than=disconnected_at,
                    connected_at=kept.connected_at,
                )
                if not saved:
                    self.queue_disconnect_save(
                        kept.session_id,
                        kept.run_id,
                        state,
                        disconnected_at=disconnected_at,
                        connected_at=kept.connected_at,
                    )
        await self._event(kept, "net", f"VPN disconnected: {reason}")

    async def _save(self, kept: KeptVpn) -> None:
        self.clear_pending_disconnect(kept.session_id)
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
            if kept.stopping.is_set() or self._kept.get(kept.session_id) is not kept:
                return
            kept.tunnel.status = "reconnecting"
            kept.tunnel.error = reason
            await self._save(kept)
            await self._event(kept, "steer", f"VPN tunnel dropped ({reason}); reconnecting")
            last = reason
            for attempt in range(attempts):
                if kept.stopping.is_set() or self._kept.get(kept.session_id) is not kept:
                    return
                if attempt:
                    try:
                        await asyncio.wait_for(kept.stopping.wait(), timeout=RECONNECT_BACKOFF[attempt - 1])
                        return
                    except TimeoutError:
                        pass
                    if kept.stopping.is_set() or self._kept.get(kept.session_id) is not kept:
                        return
                try:
                    await kept.tunnel.reconnect()
                except VpnError as exc:
                    last = str(exc)
                    continue
                except Exception as exc:
                    last = f"reconnect failed: {exc}"
                    continue
                if kept.stopping.is_set() or self._kept.get(kept.session_id) is not kept:
                    return
                await self._save(kept)
                await self._event(kept, "net", f"VPN reconnected: tunnel address {kept.tunnel.tunnel_ip}")
                return
            if kept.stopping.is_set() or self._kept.get(kept.session_id) is not kept:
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
