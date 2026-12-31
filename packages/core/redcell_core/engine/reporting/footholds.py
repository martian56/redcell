"""Reverse shells and listeners that are still open, in the shape of the other things left on a target."""

from __future__ import annotations

import re
from types import SimpleNamespace

from ...repositories import listeners as listeners_repo
from ...repositories import shells as shells_repo

OPEN = "open"


def shell_row(shell) -> SimpleNamespace:
    host = shell.remote_addr.rsplit(":", 1)[0]
    return SimpleNamespace(
        id=shell.id, kind="reverse shell", host=host, location=shell.remote_addr,
        description="A shell on the target that is still connected to REDCELL.", status=OPEN,
        note="still connected when this report was written", created_at=shell.created_at)


def listener_row(listener, host: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        id=listener.id, kind="listener", host=host, location=listener.bind,
        description="A REDCELL port that still accepts connections from the target.", status=OPEN,
        note="still open when this report was written", created_at=listener.created_at)


async def open_footholds(s, session_id: str) -> list[SimpleNamespace]:
    """A reverse shell row with no remote address is only waiting for a connection, so its listener stands for it.

    The shell opened with a remote listener keeps the machine it runs on, which the listener row does not store."""
    shells = await shells_repo.list_for_session(s, session_id, kind="reverse", status="running")
    listeners = await listeners_repo.list_for_session(s, session_id, status="listening")
    machines = {sh.id: sh.host or "" for sh in shells}
    return [shell_row(sh) for sh in shells if sh.remote_addr] + [
        listener_row(ls, machines.get(shells_repo.id_for_listener(ls.id), "")) for ls in listeners]


def where_left(row) -> str:
    if not row.host:
        return row.location
    host = re.escape(row.host)
    leads = rf"(?:[a-z][a-z0-9+.-]*://)?(?:\[{host}\]|{host})(?![\w.@-]|[^\x00-\x7f])"
    return row.location if re.match(leads, row.location, re.I | re.A) else f"{row.location} ({row.host})"


def left_summary(rows: list) -> str:
    """One sentence for the front of the report, or nothing when the targets are clean."""
    if not rows:
        return ""
    names = (("reverse shell", "reverse shell", "reverse shells"), ("listener", "listener", "listeners"))
    parts = []
    for kind, one, many in names:
        n = sum(1 for r in rows if r.kind == kind)
        if n:
            parts.append(f"{n} {one if n == 1 else many} still open")
    changes = sum(1 for r in rows if r.status != OPEN)
    if changes:
        parts.append(f"{changes} {'change' if changes == 1 else 'changes'} not removed from the targets")
    return f"When this report was written there was still something to close: {', '.join(parts)}. See Left on Target."
