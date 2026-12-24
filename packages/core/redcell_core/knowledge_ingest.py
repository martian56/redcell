"""Load parsed corpus records into the knowledge store, with optional embeddings."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass

from .db import session_scope
from .embedding_scores import Embedding
from .knowledge_corpus import CorpusRecord
from .repositories import memory as memory_repo

EMBED_CONCURRENCY = 4

Embedder = Callable[[str], Awaitable[Embedding | None]]


@dataclass
class IngestCounts:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    embedded: int = 0
    embed_failed: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


async def default_embedder() -> tuple[Embedder, str]:
    """The embedder chosen in Settings and the label of its model."""
    from .engine.embeddings import active_target, embed_text

    target = await active_target()

    async def embed(text: str) -> Embedding | None:
        return await embed_text(text, target)

    return embed, target.label


def _dedupe(records: Sequence[CorpusRecord]) -> list[CorpusRecord]:
    seen: dict[tuple[str, str], CorpusRecord] = {}
    for r in records:
        seen.setdefault((r.source, r.external_id), r)
    return list(seen.values())


async def ingest_records(
    records: Sequence[CorpusRecord],
    embed: bool = True,
    embedder: Embedder | None = None,
    concurrency: int = EMBED_CONCURRENCY,
) -> IngestCounts:
    counts = IngestCounts()
    records = _dedupe(records)
    if not records:
        return counts

    model = None
    if embed and embedder is None:
        embedder, model = await default_embedder()

    existing: dict[tuple[str, str], tuple[str, bool]] = {}
    async with session_scope() as s:
        for source in {r.source for r in records}:
            for eid, state in (await memory_repo.contents_for_source(s, source, model)).items():
                existing[(source, eid)] = state

    vectors: dict[tuple[str, str], Embedding] = {}
    if embed and embedder is not None:
        todo = []
        for r in records:
            prev = existing.get((r.source, r.external_id))
            if prev is None or prev[0] != r.content or not prev[1]:
                todo.append(r)
        sem = asyncio.Semaphore(max(1, concurrency))

        async def run(r: CorpusRecord) -> None:
            async with sem:
                try:
                    vec = await embedder(r.content)
                except Exception:
                    vec = None
            if vec:
                vectors[(r.source, r.external_id)] = vec
                counts.embedded += 1
            else:
                counts.embed_failed += 1

        await asyncio.gather(*(run(r) for r in todo))

    async with session_scope() as s:
        for r in records:
            _, outcome = await memory_repo.upsert_reference(s, {
                "source": r.source,
                "external_id": r.external_id,
                "content": r.content,
                "tags": r.tags,
                "url": r.url,
                "license": r.license,
                "category": "reference",
                "embedding": vectors.get((r.source, r.external_id)),
            })
            setattr(counts, outcome, getattr(counts, outcome) + 1)
    return counts
