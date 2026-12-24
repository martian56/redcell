from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from redcell_core.db import session_scope
from redcell_core.repositories import memory as memory_repo
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.schemas import (
    CreateKnowledgeInput,
    EngagementMemory,
    KnowledgeEntry,
    LlmSettings,
    MemorySearchInput,
    UpdateKnowledgeInput,
)
from redcell_core.security import current_user

router = APIRouter(tags=["memory"], prefix="/memory", dependencies=[Depends(current_user)])

_EMBEDS_WITH_OWN_KEY = ("openai", "openrouter", "google")


@router.get("/engagements", response_model=list[EngagementMemory])
async def list_engagements(
    session_id: str | None = Query(None),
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


@router.get("/knowledge", response_model=list[KnowledgeEntry])
async def list_knowledge(
    category: str | None = Query(None),
    q: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    async with session_scope() as s:
        rows = await memory_repo.list_knowledge(s, limit=limit, offset=offset, category=category, q=q)
    return [KnowledgeEntry.model_validate(r) for r in rows]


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
    if body.content is not None:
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
    embedding = await _embed(body.query)
    if not embedding:
        raise HTTPException(503, "Search is unavailable: the query could not be embedded. "
                                 "Check the provider and its API key in Settings.")
    async with session_scope() as s:
        memories = await memory_repo.search_similar(
            s, embedding, limit=body.limit, category=body.category
        )
        knowledge = await memory_repo.search_knowledge(
            s, embedding, limit=body.limit, category=body.category
        )
    results: list = []
    for m in memories:
        results.append(EngagementMemory.model_validate(m))
    for k in knowledge:
        results.append(KnowledgeEntry.model_validate(k))
    return results


async def _embed(text: str) -> list[float] | None:
    from redcell_core.engine.embeddings import embed_text

    try:
        async with session_scope() as s:
            cfg = await settings_repo.get(s)
            llm_cfg = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
            if llm_cfg.provider in _EMBEDS_WITH_OWN_KEY:
                api_key, api_base = await creds_repo.get_secret(s, llm_cfg.provider)
                if api_key and (not llm_cfg.api_base or llm_cfg.api_base == api_base):
                    llm_cfg.api_key, llm_cfg.api_base = api_key, api_base
        return await embed_text(text, llm_cfg)
    except Exception:
        return None
