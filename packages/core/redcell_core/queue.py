"""arq job queue helpers, shared by the API (enqueue side) and the worker."""

from __future__ import annotations

from arq import create_pool
from arq.connections import RedisSettings

from .config import settings, url_password


def redis_settings() -> RedisSettings:
    parsed = RedisSettings.from_dsn(settings.redis_url)
    parsed.username = parsed.username or None
    parsed.password = url_password(settings.redis_url) or None
    return parsed


async def enqueue(
    func: str,
    *args,
    job_id: str | None = None,
    defer_by: int | float | None = None,
) -> None:
    pool = await create_pool(redis_settings())
    try:
        await pool.enqueue_job(func, *args, _job_id=job_id, _defer_by=defer_by)
    finally:
        await pool.aclose()
