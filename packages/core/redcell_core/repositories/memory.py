from __future__ import annotations

import re
from typing import Literal

from sqlalchemy import Text, case, cast, func, literal_column, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.memory import EngagementMemory, KnowledgeEntry
from . import ids

LEARNED_SOURCE = "run"
PITFALL = "pitfall"
LESSON_CONFIDENCE = 0.6
CONFIRMATION_STEP = 0.1
DUPLICATE_DISTANCE = 0.1
RELEVANT_DISTANCE = 0.7
MAX_TERMS = 24
LESSON_LOCK = 7_301_944

_TERM_RE = re.compile(r"[a-z0-9][a-z0-9.+#-]*")
_COMMON_TERMS = frozenset(
    "the and for with from that this then than into onto over under all any are was were been being has have had "
    "not but use using used its their them they you your our can could should would will may must when where which "
    "while who how what why out off also only each every other more most some such run runs test tests testing "
    "tested check find look try target targets host hosts server servers service services application app apps web "
    "website site page pages http https assessment security pentest engagement objective task report result results "
    "general network code mobile osint vulnerability vulnerabilities start first next possible".split())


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
    q: str | None = None, origin: str | None = None
) -> list[KnowledgeEntry]:
    from ._query import search
    stmt = select(KnowledgeEntry)
    if category:
        stmt = stmt.where(KnowledgeEntry.category == category)
    if origin == "learned":
        stmt = stmt.where(KnowledgeEntry.source == LEARNED_SOURCE)
    elif origin == "operator":
        stmt = stmt.where(KnowledgeEntry.source.is_(None))
    elif origin == "imported":
        stmt = stmt.where(KnowledgeEntry.source != LEARNED_SOURCE)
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


async def has_knowledge(s: AsyncSession) -> bool:
    return (await s.scalars(select(KnowledgeEntry.id).limit(1))).first() is not None


def knowledge_terms(text: str) -> list[str]:
    """The distinctive words of a text, in order, for keyword matching."""
    terms: list[str] = []
    for raw in _TERM_RE.findall((text or "").lower()):
        term = raw.strip(".-")
        if len(term) > 2 and term not in _COMMON_TERMS and term not in terms:
            terms.append(term)
        if len(terms) == MAX_TERMS:
            break
    return terms


def _trust():
    return 0.5 + KnowledgeEntry.confidence / 2


async def match_knowledge(
    s: AsyncSession, text: str, limit: int = 5, *, unembedded_only: bool = False
) -> list[KnowledgeEntry]:
    """Entries that share a tag or at least two words with the text, best match first."""
    terms = knowledge_terms(text)
    if not terms:
        return []
    english = literal_column("'english'::regconfig")
    doc = func.to_tsvector(english, KnowledgeEntry.content + " " + cast(KnowledgeEntry.tags, Text))
    hits = sum(case((doc.op("@@")(func.plainto_tsquery(english, term)), 1), else_=0) for term in terms)
    tags = [*terms, *(f"{a}-{b}" for a, b in zip(terms, terms[1:], strict=False))]
    score = hits + case((KnowledgeEntry.tags.has_any(cast(tags, ARRAY(Text))), 2), else_=0)
    stmt = select(KnowledgeEntry).where(score >= min(2, len(terms)))
    if unembedded_only:
        stmt = stmt.where(KnowledgeEntry.embedding.is_(None))
    stmt = stmt.order_by((score * _trust()).desc(), KnowledgeEntry.updated_at.desc()).limit(limit)
    return list((await s.scalars(stmt)).all())


async def relevant_knowledge(
    s: AsyncSession, text: str, embedding: list[float] | None, limit: int = 3
) -> list[KnowledgeEntry]:
    """Entries close to the text by meaning, then by keyword for entries that have no embedding.
    Closeness is weighted by confidence, so a confirmed entry beats a single observation."""
    if not embedding:
        return await match_knowledge(s, text, limit)
    distance = KnowledgeEntry.embedding.cosine_distance(embedding)
    stmt = (select(KnowledgeEntry)
            .where(KnowledgeEntry.embedding.is_not(None), distance <= RELEVANT_DISTANCE)
            .order_by(((1 - distance) * _trust()).desc()).limit(limit))
    rows = list((await s.scalars(stmt)).all())
    if len(rows) < limit:
        rows += await match_knowledge(s, text, limit - len(rows), unembedded_only=True)
    return rows


def normalized_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


async def find_duplicate(
    s: AsyncSession, content: str, embedding: list[float] | None, category: str
) -> KnowledgeEntry | None:
    """An entry that says the same thing. What worked and what did not are never the same lesson."""
    stored = func.trim(func.regexp_replace(func.lower(KnowledgeEntry.content), "[^a-z0-9]+", " ", "g"))
    row = (await s.scalars(select(KnowledgeEntry).where(stored == normalized_text(content)).limit(1))).first()
    if row is not None or not embedding:
        return row
    distance = KnowledgeEntry.embedding.cosine_distance(embedding)
    same_kind = (KnowledgeEntry.category == PITFALL) if category == PITFALL else (KnowledgeEntry.category != PITFALL)
    stmt = (select(KnowledgeEntry)
            .where(KnowledgeEntry.embedding.is_not(None), same_kind, distance <= DUPLICATE_DISTANCE)
            .order_by(distance).limit(1))
    return (await s.scalars(stmt)).first()


async def store_lesson(
    s: AsyncSession, *, session_id: str, run_id: str, content: str, category: str, tags: list[str],
    embedding: list[float] | None,
) -> tuple[KnowledgeEntry, Literal["created", "confirmed", "repeated"]]:
    """Save a lesson from a run, or count it as a confirmation of the entry that already says it.
    A session confirms an entry once, however many times it runs."""
    await s.execute(select(func.pg_advisory_xact_lock(LESSON_LOCK)))
    row = await find_duplicate(s, content, embedding, category)
    if row is None:
        row = await create_knowledge(s, {
            "content": content, "category": category, "tags": tags, "source_sessions": [session_id],
            "confidence": LESSON_CONFIDENCE, "embedding": embedding, "source": LEARNED_SOURCE,
            "external_id": run_id,
        })
        return row, "created"
    if row.embedding is None and embedding:
        row.embedding = embedding
    if session_id in (row.source_sessions or []):
        await s.flush()
        return row, "repeated"
    row.source_sessions = [*(row.source_sessions or []), session_id]
    row.confidence = min(1.0, round(row.confidence + CONFIRMATION_STEP, 2))
    row.updated_at = ids.now_iso()
    await s.flush()
    return row, "confirmed"
