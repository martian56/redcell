"""Process-wide live services shared across runs in the worker: the reverse-shell
listener manager (its bound sockets must outlive any single run)."""

from __future__ import annotations

from ..bus import bus
from ..db import session_scope
from ..logs import get_logger
from ..repositories import listeners as listeners_repo
from ..repositories import shells as shells_repo
from ..shell_output import persist as persist_shell_output
from .listeners import ListenerManager
from .ngrok import NgrokManager

_listeners: ListenerManager | None = None
_ngrok: NgrokManager | None = None


def get_listener_manager() -> ListenerManager:
    global _listeners
    if _listeners is None:
        _listeners = ListenerManager(bus)
    return _listeners


def get_ngrok_manager() -> NgrokManager:
    global _ngrok
    if _ngrok is None:
        _ngrok = NgrokManager()
    return _ngrok


async def reconcile_live_connections() -> dict[str, list[str]]:
    """Mark reverse shells and listeners that no live connection backs as closed, keeping
    the terminal output of each closed shell in the database.

    The worker owns the listener sockets and reverse-shell connections, so on
    worker startup anything the database still records as running or listening
    but the manager does not hold has died with the previous process. Live ids
    the manager currently holds are left untouched, so a reconcile never closes
    a connection another part of this process still owns."""
    lm = get_listener_manager()
    live_listener_ids = lm.live_listener_ids()
    live_shell_ids = lm.live_shell_ids()
    async with session_scope() as s:
        shells_closed = await shells_repo.close_stale_reverse(s, live_shell_ids)
        for shell_id in shells_closed:
            await persist_shell_output(bus, s, shell_id)
        listeners_closed = await listeners_repo.close_stale(s, live_listener_ids)
    if shells_closed or listeners_closed:
        get_logger("engine.live").info(
            "reconciled stale connections at startup: %d shell(s), %d listener(s) marked closed",
            len(shells_closed), len(listeners_closed))
    return {"shells": shells_closed, "listeners": listeners_closed}
