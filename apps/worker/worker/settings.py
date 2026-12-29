"""arq worker entrypoint:  uv run arq worker.settings.WorkerSettings"""

from __future__ import annotations

import asyncio
import contextlib

from arq import cron
from redcell_core import liveness, shell_output, steer
from redcell_core.bus import bus
from redcell_core.config import settings
from redcell_core.logs import configure as configure_logging
from redcell_core.queue import redis_settings
from redcell_core.storage import storage

from .tasks import (
    compact_run,
    generate_report,
    operate_shell,
    plan_turn,
    reindex_embeddings,
    resume_running,
    retest_finding,
    retest_findings,
    run_engagement,
    watch_for_lost_runs,
)


async def on_startup(ctx) -> None:
    configure_logging()
    await bus.connect()
    await storage.ensure_buckets()
    from redcell_core.engine.live import reconcile_live_connections
    await reconcile_live_connections()
    await bus.mark_buffered_shells_dirty()
    for run_id in await steer.clear_planning_locks():
        await ctx["redis"].enqueue_job("plan_turn", run_id)
    ctx["shell_flush"] = asyncio.create_task(shell_output.flush_forever(bus))
    await liveness.queue_recovery(ctx["redis"])
    ctx["lost_runs"] = asyncio.create_task(watch_for_lost_runs(ctx))


async def on_shutdown(ctx) -> None:
    for name in ("lost_runs", "shell_flush"):
        task = ctx.pop(name, None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    with contextlib.suppress(Exception):
        await shell_output.flush_pending(bus)
    await bus.close()


class WorkerSettings:
    functions = [run_engagement, plan_turn, resume_running, operate_shell, generate_report, retest_finding,
                 retest_findings, reindex_embeddings, compact_run]
    cron_jobs = [cron(reindex_embeddings, minute=set(range(0, 60, 10)), run_at_startup=True, max_tries=1)]
    on_startup = on_startup
    on_shutdown = on_shutdown
    redis_settings = redis_settings()
    # Concurrently active runs are long-lived asyncio tasks in one loop; keep the
    # ceiling modest and tunable (REDCELL_WORKER_MAX_JOBS) rather than arq's 10 or
    # a fixed 50.
    max_jobs = settings.worker_max_jobs
    # Run jobs stream far longer than arq's 300s default; a day is a ceiling,
    # not an expected duration (restart re-enqueues via resume_running).
    job_timeout = 60 * 60 * 24
    keep_result = 5

