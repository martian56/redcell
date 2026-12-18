"""Background tasks started by request handlers, tracked so they finish before the app shuts down."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

SHUTDOWN_GRACE = 5.0

_tasks: set[asyncio.Task[Any]] = set()


def spawn(coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def pending() -> set[asyncio.Task[Any]]:
    loop = asyncio.get_running_loop()
    return {t for t in _tasks if not t.done() and t.get_loop() is loop}


async def drain() -> None:
    while tasks := pending():
        await asyncio.gather(*tasks, return_exceptions=True)


async def shutdown(grace: float | None = None) -> None:
    tasks = pending()
    if not tasks:
        return
    _, late = await asyncio.wait(tasks, timeout=SHUTDOWN_GRACE if grace is None else grace)
    for t in late:
        t.cancel()
    if late:
        await asyncio.gather(*late, return_exceptions=True)
