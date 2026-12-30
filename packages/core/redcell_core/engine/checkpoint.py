"""Durable checkpointing for the LangGraph orchestrator loop, keyed by
thread_id = run_id, stored in the same Postgres database as everything else.
This only holds transient agent-loop state; business data lives in its own
tables. One connection pool is shared across runs."""

from __future__ import annotations

import asyncio

from sqlalchemy import column, delete, func, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..logs import get_logger

_TABLES = ("checkpoint_writes", "checkpoints", "checkpoint_blobs")

_saver = None
_lock = asyncio.Lock()


def _checkpoint_uri() -> str:
    return (
        settings.database_url.replace("+asyncpg", "").replace("postgresql+psycopg", "postgresql")
    )


async def get_checkpointer():
    """Return a process-wide AsyncPostgresSaver (lazily created and migrated), or
    None when checkpointing is disabled (for example in unit tests)."""
    global _saver
    if not settings.checkpoint_enabled:
        return None
    if _saver is not None:
        return _saver

    # psycopg's async driver refuses to run on Windows' ProactorEventLoop, but the
    # worker needs that loop for asyncio subprocesses (docker exec), and the two are
    # mutually exclusive in one loop. Detect it up front and fail fast with a clear
    # reason instead of letting the pool hang for its full 30s connect timeout on
    # every run. Crash-resume still works on Linux, whose default loop supports both.
    if type(asyncio.get_running_loop()).__name__ == "ProactorEventLoop":
        raise RuntimeError(
            "psycopg async needs a selector event loop; this Windows worker runs on "
            "ProactorEventLoop for docker subprocess support (crash-resume is Linux-only)"
        )

    async with _lock:
        if _saver is not None:
            return _saver

        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        pool = AsyncConnectionPool(
            conninfo=_checkpoint_uri(),
            max_size=5,
            open=False,
            kwargs={"autocommit": True, "row_factory": dict_row},
        )
        try:
            await pool.open()
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
        except Exception:
            await pool.close()
            raise
        _saver = saver
        return _saver


async def prune(run_id: str) -> None:
    """Drop all but the newest checkpoint of a run. Each one holds a full copy of the conversation."""
    try:
        saver = await get_checkpointer()
        if saver is not None:
            await saver.aprune([run_id])
    except Exception:
        get_logger("engine.checkpoint").warning("could not prune the checkpoints of run %s", run_id, exc_info=True)


async def forget(s: AsyncSession, run_ids: list[str]) -> None:
    """Delete every checkpoint of the given runs in the caller's transaction, also when saving is off."""
    if not run_ids:
        return
    for name in _TABLES:
        if await s.scalar(select(func.to_regclass(name).is_not(None))):
            await s.execute(delete(table(name, column("thread_id"))).where(column("thread_id").in_(run_ids)))
