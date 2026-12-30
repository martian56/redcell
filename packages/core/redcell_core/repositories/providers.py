from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Provider
from . import ids

CUSTOM = "custom"


async def list_all(s: AsyncSession) -> list[Provider]:
    return list((await s.scalars(select(Provider).order_by(Provider.label))).all())


async def upsert_many(s: AsyncSession, entries: list[dict]) -> None:
    for e in entries:
        row = await s.get(Provider, e["id"])
        if row is None:
            row = Provider(id=e["id"], created_at=ids.now_iso())
            s.add(row)
        row.label = e["label"]
        row.models = e.get("models", [])
        row.needs_key = e.get("needs_key", True)
    await s.flush()


async def ready_ids(s: AsyncSession) -> set[str]:
    """Providers the operator can use now: they have a key, need none, or are a custom endpoint with an address.
    A saved key that cannot be read rules a provider out, because a run would stop on it."""
    from . import provider_credentials as creds_repo
    from . import settings as settings_repo
    stored = await creds_repo.list_status(s)
    keyed = {c["provider_id"] for c in stored if c["has_key"]}
    bases = {c["provider_id"] for c in stored if c["api_base"]}
    unreadable = {c["provider_id"] for c in stored if c["unreadable"]}
    base = (await settings_repo.get(s)).llm or {}
    if base.get("api_key") and base.get("provider"):
        keyed.add(base["provider"])
    if base.get("api_base") and base.get("provider"):
        bases.add(base["provider"])
    return {p.id for p in await list_all(s)
            if p.id not in unreadable
            and (p.id in bases if p.id == CUSTOM else p.id in keyed or not p.needs_key)}


async def available(s: AsyncSession) -> list[tuple[str, str, str]]:
    ready = await ready_ids(s)
    out: list[tuple[str, str, str]] = []
    for p in await list_all(s):
        if p.id not in ready:
            continue
        for m in p.models:
            out.append((p.id, p.label, m))
    return out
