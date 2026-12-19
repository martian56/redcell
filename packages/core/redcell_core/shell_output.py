"""Durable copies of terminal output. Redis holds the live buffer of every shell;
the `shells.buffer` column keeps a copy that survives a Redis flush or restart.
The copy is written when a shell stops producing output and by a periodic flush
of the shells whose live buffer changed since the last one."""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .bus import Bus, trim_shell_buffer
from .db import session_scope
from .logs import get_logger
from .models import Shell

FLUSH_INTERVAL_SECONDS = 30
FLUSH_BATCH = 200
FLUSH_MAX_BATCHES = 10

_log = get_logger("shell_output")


def _storable(text: str) -> str:
    return trim_shell_buffer(text.replace("\x00", ""))


async def _sync(bus: Bus, row: Shell) -> None:
    text = _storable(await bus.shell_buffer_with_history(row.id, row.buffer or ""))
    if text and text != row.buffer:
        row.buffer = text


async def persist(bus: Bus, s: AsyncSession, shell_id: str) -> None:
    row = await s.get(Shell, shell_id, with_for_update=True, populate_existing=True)
    if row is None:
        return
    try:
        await _sync(bus, row)
    except Exception as exc:
        _log.warning("could not save the output of shell %s: %s", shell_id, type(exc).__name__)
        return
    await s.flush()


async def flush_changed(bus: Bus, limit: int = FLUSH_BATCH) -> list[str]:
    ids = await bus.take_dirty_shells(limit)
    if not ids:
        return []
    try:
        async with session_scope() as s:
            stmt = (select(Shell).where(Shell.id.in_(ids)).order_by(Shell.id).with_for_update()
                    .execution_options(populate_existing=True))
            rows = (await s.scalars(stmt)).all()
            for row in rows:
                await _sync(bus, row)
    except BaseException:
        await asyncio.shield(bus.mark_shells_dirty(ids))
        raise
    for orphan in set(ids) - {row.id for row in rows}:
        await bus.clear_shell_buffer(orphan)
    return ids


def pick_buffer(live: str, stored: str | None) -> str:
    return live or stored or ""


async def flush_pending(bus: Bus) -> None:
    for _ in range(FLUSH_MAX_BATCHES):
        if len(await flush_changed(bus)) < FLUSH_BATCH:
            return


async def flush_forever(bus: Bus, interval: float = FLUSH_INTERVAL_SECONDS) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await flush_pending(bus)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log.warning("terminal output flush failed: %s", type(exc).__name__)
