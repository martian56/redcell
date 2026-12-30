from __future__ import annotations

import re
from typing import Literal, NamedTuple

from sqlalchemy import Text, and_, case, cast, func, literal, literal_column, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from ..embedding_scores import Embedding, limits
from ..models.memory import EngagementMemory, KnowledgeEntry
from . import ids

LEARNED_SOURCE = "run"
PITFALL = "pitfall"
LESSON_CONFIDENCE = 0.6
CONFIRMATION_STEP = 0.1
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


def _set_embedding(row: EngagementMemory | KnowledgeEntry, embedding: Embedding | None) -> None:
    row.embedding = embedding.values if embedding else None
    row.embedding_model = embedding.model if embedding else None


def _indexed(table, model: str):
    return and_(table.embedding.is_not(None), table.embedding_model == model)


def _not_indexed(table, model: str):
    return or_(table.embedding.is_(None), table.embedding_model.is_distinct_from(model))


def _similarity(table, embedding: Embedding):
    """Cosine similarity, and nothing for a vector of another model or length. The case expression keeps
    Postgres from comparing those at all, which would be an error."""
    same_space = and_(_indexed(table, embedding.model), func.vector_dims(table.embedding) == len(embedding.values))
    return case((same_space, 1 - table.embedding.cosine_distance(embedding.values)))


async def create_memory(s: AsyncSession, data: dict) -> EngagementMemory:
    row = EngagementMemory(
        id=data.get("id") or ids.new_id("em"),
        session_id=data["session_id"],
        run_id=data["run_id"],
        summary=data["summary"],
        category=data.get("category", "general"),
        tags=data.get("tags") or [],
        created_at=data.get("created_at") or ids.now_iso(),
    )
    _set_embedding(row, data.get("embedding"))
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
        source=data.get("source"),
        external_id=data.get("external_id"),
        license=data.get("license"),
        url=data.get("url"),
        created_at=data.get("created_at") or now,
        updated_at=data.get("updated_at") or now,
    )
    _set_embedding(row, data.get("embedding"))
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
    embedding = data.get("embedding")
    if row.content == data["content"]:
        if embedding and row.embedding_model != embedding.model:
            _set_embedding(row, embedding)
            row.updated_at = ids.now_iso()
            await s.flush()
            return row, "updated"
        return row, "unchanged"
    row.content = data["content"]
    row.tags = data.get("tags") or []
    row.url = data.get("url")
    row.license = data.get("license")
    _set_embedding(row, embedding)
    row.updated_at = ids.now_iso()
    await s.flush()
    return row, "updated"


async def contents_for_source(s: AsyncSession, source: str, model: str | None = None) -> dict[str, tuple[str, bool]]:
    """Text of every entry of a source, and whether it has a vector from the model (any model when none is given)."""
    has_vector = _indexed(KnowledgeEntry, model) if model else KnowledgeEntry.embedding.is_not(None)
    stmt = select(KnowledgeEntry.external_id, KnowledgeEntry.content, has_vector).where(KnowledgeEntry.source == source)
    return {eid: (content, bool(has)) for eid, content, has in (await s.execute(stmt)).all() if eid}


async def count_by_source(s: AsyncSession) -> list[tuple[str | None, int]]:
    stmt = select(KnowledgeEntry.source, func.count()).group_by(KnowledgeEntry.source).order_by(
        KnowledgeEntry.source
    )
    return [(src, n) for src, n in (await s.execute(stmt)).all()]


def _filter_memories(stmt, session_id: str | None, category: str | None, q: str | None):
    from ._query import search
    if session_id:
        stmt = stmt.where(EngagementMemory.session_id == session_id)
    if category:
        stmt = stmt.where(EngagementMemory.category == category)
    return search(stmt, q, [EngagementMemory.summary])


async def list_memories(
    s: AsyncSession, session_id: str | None = None, limit: int = 50, offset: int = 0,
    category: str | None = None, q: str | None = None
) -> list[EngagementMemory]:
    stmt = _filter_memories(select(EngagementMemory), session_id, category, q)
    stmt = stmt.order_by(EngagementMemory.created_at.desc(), EngagementMemory.id).offset(offset).limit(limit)
    return list((await s.scalars(stmt)).all())


async def count_memories(
    s: AsyncSession, session_id: str | None = None, category: str | None = None, q: str | None = None
) -> int:
    stmt = _filter_memories(select(func.count()).select_from(EngagementMemory), session_id, category, q)
    return await s.scalar(stmt) or 0


def _filter_knowledge(stmt, category: str | None, q: str | None, origin: str | None):
    from ._query import search
    if category:
        stmt = stmt.where(KnowledgeEntry.category == category)
    if origin == "learned":
        stmt = stmt.where(KnowledgeEntry.source == LEARNED_SOURCE)
    elif origin == "operator":
        stmt = stmt.where(KnowledgeEntry.source.is_(None))
    elif origin == "imported":
        stmt = stmt.where(KnowledgeEntry.source != LEARNED_SOURCE)
    return search(stmt, q, [KnowledgeEntry.content])


async def list_knowledge(
    s: AsyncSession, limit: int = 50, offset: int = 0, category: str | None = None,
    q: str | None = None, origin: str | None = None
) -> list[KnowledgeEntry]:
    stmt = _filter_knowledge(select(KnowledgeEntry), category, q, origin)
    stmt = stmt.order_by(KnowledgeEntry.created_at.desc(), KnowledgeEntry.id).offset(offset).limit(limit)
    return list((await s.scalars(stmt)).all())


async def count_knowledge(
    s: AsyncSession, category: str | None = None, q: str | None = None, origin: str | None = None
) -> int:
    stmt = _filter_knowledge(select(func.count()).select_from(KnowledgeEntry), category, q, origin)
    return await s.scalar(stmt) or 0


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
        _set_embedding(row, data["embedding"])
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


def _keyword_score(table, text_column, terms: list[str]):
    english = literal_column("'english'::regconfig")
    doc = func.to_tsvector(english, text_column + " " + cast(table.tags, Text))
    hits = sum(case((doc.op("@@")(func.plainto_tsquery(english, term)), 1), else_=0) for term in terms)
    tags = [*terms, *(f"{a}-{b}" for a, b in zip(terms, terms[1:], strict=False))]
    lowered = cast(func.lower(cast(table.tags, Text)), JSONB)
    return hits + case((lowered.has_any(cast(tags, ARRAY(Text))), 2), else_=0)


async def match_knowledge(
    s: AsyncSession, text: str, limit: int = 5, *, not_indexed_by: str | None = None, category: str | None = None
) -> list[KnowledgeEntry]:
    """Entries that share a tag or at least two words with the text, best match first."""
    terms = knowledge_terms(text)
    if not terms:
        return []
    score = _keyword_score(KnowledgeEntry, KnowledgeEntry.content, terms)
    stmt = select(KnowledgeEntry).where(score >= min(2, len(terms)))
    if not_indexed_by:
        stmt = stmt.where(_not_indexed(KnowledgeEntry, not_indexed_by))
    if category:
        stmt = stmt.where(KnowledgeEntry.category == category)
    stmt = stmt.order_by((score * _trust()).desc(), KnowledgeEntry.updated_at.desc()).limit(limit)
    return list((await s.scalars(stmt)).all())


async def match_memories(
    s: AsyncSession, text: str, limit: int = 5, *, not_indexed_by: str | None = None, category: str | None = None
) -> list[EngagementMemory]:
    """Run summaries that share a tag or at least two words with the text, best match first."""
    terms = knowledge_terms(text)
    if not terms:
        return []
    score = _keyword_score(EngagementMemory, EngagementMemory.summary, terms)
    stmt = select(EngagementMemory).where(score >= min(2, len(terms)))
    if not_indexed_by:
        stmt = stmt.where(_not_indexed(EngagementMemory, not_indexed_by))
    if category:
        stmt = stmt.where(EngagementMemory.category == category)
    stmt = stmt.order_by(score.desc(), EngagementMemory.created_at.desc()).limit(limit)
    return list((await s.scalars(stmt)).all())


async def _search(s: AsyncSession, table, match, text: str, embedding: Embedding | None, limit: int,
                  category: str | None) -> list:
    """Close matches first, then keyword matches among the rows that still wait for a vector, then the rest."""
    if not embedding:
        return await match(s, text, limit, category=category)
    similarity = _similarity(table, embedding)
    stmt = select(table, similarity).where(_indexed(table, embedding.model), similarity.is_not(None))
    if category:
        stmt = stmt.where(table.category == category)
    found = (await s.execute(stmt.order_by(similarity.desc()).limit(limit))).all()
    relevant = limits(embedding.model).relevant
    close = [row for row, score in found if score >= relevant]
    far = [row for row, score in found if score < relevant]
    waiting = await match(s, text, limit, not_indexed_by=embedding.model, category=category)
    return [*close, *waiting, *far][:limit]


async def search_memories(
    s: AsyncSession, text: str, embedding: Embedding | None, limit: int = 5, category: str | None = None
) -> list[EngagementMemory]:
    return await _search(s, EngagementMemory, match_memories, text, embedding, limit, category)


async def search_knowledge(
    s: AsyncSession, text: str, embedding: Embedding | None, limit: int = 5, category: str | None = None
) -> list[KnowledgeEntry]:
    return await _search(s, KnowledgeEntry, match_knowledge, text, embedding, limit, category)


async def relevant_memories(
    s: AsyncSession, embedding: Embedding, session_id: str, limit: int = 3
) -> list[EngagementMemory]:
    """Summaries of earlier runs in the same session, close to the text by meaning.
    They name targets and findings, so they never cross into another session."""
    similarity = _similarity(EngagementMemory, embedding)
    stmt = (select(EngagementMemory)
            .where(EngagementMemory.session_id == session_id,
                   _indexed(EngagementMemory, embedding.model), similarity >= limits(embedding.model).relevant)
            .order_by(similarity.desc()).limit(limit))
    return list((await s.scalars(stmt)).all())


async def relevant_knowledge(
    s: AsyncSession, text: str, embedding: Embedding | None, limit: int = 3
) -> list[KnowledgeEntry]:
    """Entries close to the text by meaning, then by keyword for entries the model has not indexed yet.
    Closeness is weighted by confidence, so a confirmed entry beats a single observation."""
    if not embedding:
        return await match_knowledge(s, text, limit)
    similarity = _similarity(KnowledgeEntry, embedding)
    stmt = (select(KnowledgeEntry)
            .where(_indexed(KnowledgeEntry, embedding.model), similarity >= limits(embedding.model).relevant)
            .order_by((similarity * _trust()).desc()).limit(limit))
    rows = list((await s.scalars(stmt)).all())
    if len(rows) < limit:
        rows += await match_knowledge(s, text, limit - len(rows), not_indexed_by=embedding.model)
    return rows


async def index_counts(s: AsyncSession, model: str) -> tuple[int, int]:
    """How many knowledge entries and run summaries there are, and how many the model has indexed."""
    total = indexed = 0
    for table in (KnowledgeEntry, EngagementMemory):
        row = (await s.execute(select(func.count(), func.count().filter(_indexed(table, model))).select_from(table))).one()
        total, indexed = total + row[0], indexed + row[1]
    return total, indexed


class Unindexed(NamedTuple):
    table: type[EngagementMemory] | type[KnowledgeEntry]
    id: str
    text: str


def _text_column(table):
    return table.content if table is KnowledgeEntry else table.summary


async def next_unindexed(s: AsyncSession, model: str, after: tuple[int, str], limit: int) -> list[Unindexed]:
    """Rows without a vector from the model, in a fixed order, after a position in it."""
    position, last = after
    out: list[Unindexed] = []
    for i, table in enumerate((KnowledgeEntry, EngagementMemory)):
        if i < position or len(out) == limit:
            continue
        stmt = select(table.id, _text_column(table)).where(_not_indexed(table, model))
        if i == position:
            stmt = stmt.where(table.id > last)
        rows = await s.execute(stmt.order_by(table.id).limit(limit - len(out)))
        out += [Unindexed(table, rid, text) for rid, text in rows.all()]
    return out


def position_of(row: Unindexed) -> tuple[int, str]:
    return (0 if row.table is KnowledgeEntry else 1), row.id


async def store_embedding(s: AsyncSession, row: Unindexed, embedding: Embedding) -> bool:
    """Save the vector unless the text changed while it was being embedded."""
    result = await s.execute(
        update(row.table).where(row.table.id == row.id, _text_column(row.table) == row.text)
        .values(embedding=embedding.values, embedding_model=embedding.model))
    return bool(result.rowcount)


def _text_key(text):
    """Text without case, spacing and a closing full stop. Operators and every script stay as they are."""
    bare = func.regexp_replace(func.lower(text), r"^\s+|[\s.!]+$", "", "g")
    return func.regexp_replace(bare, r"\s+", " ", "g")


async def find_duplicate(
    s: AsyncSession, content: str, embedding: Embedding | None, category: str
) -> KnowledgeEntry | None:
    """An entry that says the same thing. What worked and what did not are never the same lesson."""
    key = _text_key(literal(content))
    stored = func.lower(KnowledgeEntry.category)
    same_kind = (stored == PITFALL) if category == PITFALL else (stored != PITFALL)
    same_text = select(KnowledgeEntry).where(key != "", _text_key(KnowledgeEntry.content) == key, same_kind)
    row = (await s.scalars(same_text.limit(1))).first()
    if row is not None or not embedding:
        return row
    similarity = _similarity(KnowledgeEntry, embedding)
    stmt = (select(KnowledgeEntry)
            .where(_indexed(KnowledgeEntry, embedding.model), same_kind,
                   similarity >= limits(embedding.model).duplicate)
            .order_by(similarity.desc()).limit(1))
    return (await s.scalars(stmt)).first()


def _confirm(row: KnowledgeEntry, session_id: str) -> Literal["confirmed", "repeated"]:
    if session_id in (row.source_sessions or []):
        return "repeated"
    row.source_sessions = [*(row.source_sessions or []), session_id]
    row.confidence = min(1.0, round(row.confidence + CONFIRMATION_STEP, 2))
    row.updated_at = ids.now_iso()
    return "confirmed"


async def confirm_lesson(
    s: AsyncSession, kid: str, session_id: str
) -> Literal["confirmed", "repeated"] | None:
    """Count a session as a confirmation of an entry, or None when the entry is gone."""
    await s.execute(select(func.pg_advisory_xact_lock(LESSON_LOCK)))
    row = await s.get(KnowledgeEntry, kid)
    if row is None:
        return None
    outcome = _confirm(row, session_id)
    await s.flush()
    return outcome


async def store_lesson(
    s: AsyncSession, *, session_id: str, run_id: str, content: str, category: str, tags: list[str],
    embedding: Embedding | None,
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
    if embedding and row.embedding_model != embedding.model:
        _set_embedding(row, embedding)
    outcome = _confirm(row, session_id)
    await s.flush()
    return row, outcome
