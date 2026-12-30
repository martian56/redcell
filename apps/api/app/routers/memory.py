from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from redcell_core import reindex
from redcell_core.db import session_scope
from redcell_core.embedding_scores import Embedding
from redcell_core.engine.embeddings import embed_text, target_for
from redcell_core.repositories import memory as memory_repo
from redcell_core.schemas import (
    CreateKnowledgeInput,
    EmbeddingIndex,
    EngagementMemory,
    KnowledgeEntry,
    MemoryCount,
    MemorySearchInput,
    UpdateKnowledgeInput,
)
from redcell_core.security import current_user

router = APIRouter(tags=["memory"], prefix="/memory", dependencies=[Depends(current_user)])


@router.get("/engagements", response_model=list[EngagementMemory])
async def list_engagements(
    session_id: str | None = Query(None, alias="sessionId"),
    category: str | None = Query(None),
    q: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    async with session_scope() as s:
        rows = await memory_repo.list_memories(
            s, session_id=session_id, category=category, q=q, limit=limit, offset=offset
        )
    return [EngagementMemory.model_validate(r) for r in rows]


@router.get("/engagements/count", response_model=MemoryCount)
async def count_engagements(
    session_id: str | None = Query(None, alias="sessionId"),
    category: str | None = Query(None),
    q: str | None = Query(None),
):
    async with session_scope() as s:
        return MemoryCount(total=await memory_repo.count_memories(s, session_id=session_id, category=category, q=q))


@router.get("/knowledge", response_model=list[KnowledgeEntry])
async def list_knowledge(
    category: str | None = Query(None),
    origin: Literal["learned", "imported", "operator"] | None = Query(None),
    q: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    async with session_scope() as s:
        rows = await memory_repo.list_knowledge(s, limit=limit, offset=offset, category=category, q=q,
                                                origin=origin)
    return [KnowledgeEntry.model_validate(r) for r in rows]


@router.get("/knowledge/count", response_model=MemoryCount)
async def count_knowledge(
    category: str | None = Query(None),
    origin: Literal["learned", "imported", "operator"] | None = Query(None),
    q: str | None = Query(None),
):
    async with session_scope() as s:
        return MemoryCount(total=await memory_repo.count_knowledge(s, category=category, q=q, origin=origin))


@router.get("/knowledge/{kid}", response_model=KnowledgeEntry)
async def get_knowledge(kid: str):
    async with session_scope() as s:
        row = await memory_repo.get_knowledge(s, kid)
    if row is None:
        raise HTTPException(404, "knowledge entry not found")
    return KnowledgeEntry.model_validate(row)


@router.post("/knowledge", response_model=KnowledgeEntry, status_code=201)
async def create_knowledge(body: CreateKnowledgeInput):
    embedding = await _embed(body.content)
    async with session_scope() as s:
        row = await memory_repo.create_knowledge(s, {
            "content": body.content,
            "category": body.category,
            "tags": body.tags,
            "confidence": body.confidence,
            "embedding": embedding,
        })
    return KnowledgeEntry.model_validate(row)


@router.put("/knowledge/{kid}", response_model=KnowledgeEntry)
async def update_knowledge(kid: str, body: UpdateKnowledgeInput):
    data: dict = {}
    async with session_scope() as s:
        stored = await memory_repo.get_knowledge(s, kid)
        unchanged = stored is not None and stored.embedding is not None and stored.content == body.content
    if body.content is not None and not unchanged:
        data["content"] = body.content
        data["embedding"] = await _embed(body.content)
    if body.category is not None:
        data["category"] = body.category
    if body.tags is not None:
        data["tags"] = body.tags
    if body.confidence is not None:
        data["confidence"] = body.confidence
    async with session_scope() as s:
        row = await memory_repo.update_knowledge(s, kid, data)
    if row is None:
        raise HTTPException(404, "knowledge entry not found")
    return KnowledgeEntry.model_validate(row)


@router.delete("/knowledge/{kid}", status_code=204)
async def delete_knowledge(kid: str):
    async with session_scope() as s:
        deleted = await memory_repo.delete_knowledge(s, kid)
    if not deleted:
        raise HTTPException(404, "knowledge entry not found")


@router.post("/search", response_model=list[EngagementMemory | KnowledgeEntry])
async def search_memory(body: MemorySearchInput):
    """Entries close to the query by meaning, or by keywords where there is no vector to compare."""
    embedding = await _embed(body.query)
    async with session_scope() as s:
        memories = await memory_repo.search_memories(
            s, body.query, embedding, limit=body.limit, category=body.category
        )
        knowledge = await memory_repo.search_knowledge(
            s, body.query, embedding, limit=body.limit, category=body.category
        )
    results: list = []
    for m in memories:
        results.append(EngagementMemory.model_validate(m))
    for k in knowledge:
        results.append(KnowledgeEntry.model_validate(k))
    return results


@router.get("/index", response_model=EmbeddingIndex)
async def index_status() -> EmbeddingIndex:
    async with session_scope() as s:
        target = await target_for(s)
        total, indexed = await memory_repo.index_counts(s, target.label)
    reason = await reindex.problem(target)
    return EmbeddingIndex(model=target.model, total=total, indexed=indexed, running=await reindex.running(),
                          available=not reason, reason=reason)


async def _embed(text: str) -> Embedding | None:
    try:
        return await embed_text(text)
    except Exception:
        return None
