from __future__ import annotations

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.memory import EngagementMemory, KnowledgeEntry
from . import ids


async def create_memory(s: AsyncSession, data: dict) -> EngagementMemory:
    row = EngagementMemory(
        id=data.get("id") or ids.new_id("em"),
        session_id=data["session_id"],
        run_id=data["run_id"],
        summary=data["summary"],
        category=data.get("category", "general"),
        tags=data.get("tags") or [],
        embedding=data.get("embedding"),
        created_at=data.get("created_at") or ids.now_iso(),
    )
    s.add(row)
    await s.flush()
    return row


async def create_knowledge(s: AsyncSession, data: dict) -> KnowledgeEntry:
    now = ids.now_iso()
    row = KnowledgeEntry(
        id=data.get("id") or ids.new_id("ke"),
        content=data["content"],
        category=data.get("category", "technique"),
        tags=data.get("tags") or [],
        source_sessions=data.get("source_sessions") or [],
        confidence=data.get("confidence", 1.0),
        embedding=data.get("embedding"),
        source=data.get("source"),
        external_id=data.get("external_id"),
        license=data.get("license"),
        url=data.get("url"),
        created_at=data.get("created_at") or now,
        updated_at=data.get("updated_at") or now,
    )
    s.add(row)
    await s.flush()
    return row


async def get_by_external(s: AsyncSession, source: str, external_id: str) -> KnowledgeEntry | None:
    stmt = select(KnowledgeEntry).where(
        KnowledgeEntry.source == source, KnowledgeEntry.external_id == external_id
    ).limit(1)
    return (await s.scalars(stmt)).first()


async def upsert_reference(
    s: AsyncSession, data: dict
) -> tuple[KnowledgeEntry, Literal["created", "updated", "unchanged"]]:
    row = await get_by_external(s, data["source"], data["external_id"])
    if row is None:
        row = await create_knowledge(s, {**data, "category": data.get("category", "reference")})
        return row, "created"
    if row.content == data["content"]:
        if row.embedding is None and data.get("embedding") is not None:
            row.embedding = data["embedding"]
            row.updated_at = ids.now_iso()
            await s.flush()
            return row, "updated"
        return row, "unchanged"
    row.content = data["content"]
    row.tags = data.get("tags") or []
    row.url = data.get("url")
    row.license = data.get("license")
    row.embedding = data.get("embedding")
    row.updated_at = ids.now_iso()
    await s.flush()
    return row, "updated"


async def contents_for_source(s: AsyncSession, source: str) -> dict[str, tuple[str, bool]]:
    stmt = select(
        KnowledgeEntry.external_id, KnowledgeEntry.content, KnowledgeEntry.embedding.is_not(None)
    ).where(KnowledgeEntry.source == source)
    return {eid: (content, bool(has)) for eid, content, has in (await s.execute(stmt)).all() if eid}


async def count_by_source(s: AsyncSession) -> list[tuple[str | None, int]]:
    stmt = select(KnowledgeEntry.source, func.count()).group_by(KnowledgeEntry.source).order_by(
        KnowledgeEntry.source
    )
    return [(src, n) for src, n in (await s.execute(stmt)).all()]


async def search_similar(
    s: AsyncSession, embedding: list[float], limit: int = 5, category: str | None = None
) -> list[EngagementMemory]:
    stmt = select(EngagementMemory).where(EngagementMemory.embedding.is_not(None))
    if category:
        stmt = stmt.where(EngagementMemory.category == category)
    stmt = stmt.order_by(EngagementMemory.embedding.cosine_distance(embedding)).limit(limit)
    return list((await s.scalars(stmt)).all())


async def search_knowledge(
    s: AsyncSession, embedding: list[float], limit: int = 5, category: str | None = None
) -> list[KnowledgeEntry]:
    stmt = select(KnowledgeEntry).where(KnowledgeEntry.embedding.is_not(None))
    if category:
        stmt = stmt.where(KnowledgeEntry.category == category)
    stmt = stmt.order_by(KnowledgeEntry.embedding.cosine_distance(embedding)).limit(limit)
    return list((await s.scalars(stmt)).all())


async def list_memories(
    s: AsyncSession, session_id: str | None = None, limit: int = 50, offset: int = 0,
    category: str | None = None, q: str | None = None
) -> list[EngagementMemory]:
    from ._query import search
    stmt = select(EngagementMemory)
    if session_id:
        stmt = stmt.where(EngagementMemory.session_id == session_id)
    if category:
        stmt = stmt.where(EngagementMemory.category == category)
    stmt = search(stmt, q, [EngagementMemory.summary])
    stmt = stmt.order_by(EngagementMemory.created_at.desc()).offset(offset).limit(limit)
    return list((await s.scalars(stmt)).all())


async def list_knowledge(
    s: AsyncSession, limit: int = 50, offset: int = 0, category: str | None = None,
    q: str | None = None
) -> list[KnowledgeEntry]:
    from ._query import search
    stmt = select(KnowledgeEntry)
    if category:
        stmt = stmt.where(KnowledgeEntry.category == category)
    stmt = search(stmt, q, [KnowledgeEntry.content])
    stmt = stmt.order_by(KnowledgeEntry.created_at.desc()).offset(offset).limit(limit)
    return list((await s.scalars(stmt)).all())


async def get_knowledge(s: AsyncSession, kid: str) -> KnowledgeEntry | None:
    return await s.get(KnowledgeEntry, kid)


async def delete_knowledge(s: AsyncSession, kid: str) -> bool:
    row = await s.get(KnowledgeEntry, kid)
    if row is None:
        return False
    await s.delete(row)
    await s.flush()
    return True


async def update_knowledge(s: AsyncSession, kid: str, data: dict) -> KnowledgeEntry | None:
    row = await s.get(KnowledgeEntry, kid)
    if row is None:
        return None
    if "content" in data:
        row.content = data["content"]
    if "category" in data:
        row.category = data["category"]
    if "tags" in data:
        row.tags = data["tags"]
    if "confidence" in data:
        row.confidence = data["confidence"]
    if "embedding" in data:
        row.embedding = data["embedding"]
    row.updated_at = ids.now_iso()
    await s.flush()
    return row
