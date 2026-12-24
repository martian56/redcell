"""Idempotent corpus ingestion into knowledge_entries (issues #302, #303)."""

import uuid

import pytest
from redcell_core.embedding_scores import Embedding
from redcell_core.knowledge_corpus import CorpusRecord
from redcell_core.knowledge_ingest import ingest_records
from redcell_core.models.memory import KnowledgeEntry
from redcell_core.repositories import memory as memory_repo
from sqlalchemy import select


@pytest.fixture
def source():
    return f"test-corpus-{uuid.uuid4().hex[:8]}"


def _records(source: str, body: str = "Body one.") -> list[CorpusRecord]:
    return [
        CorpusRecord(source=source, external_id="T1", title="First", body=body, tags=["T1"],
                     url="https://example.test/1", license="CC BY-SA 4.0"),
        CorpusRecord(source=source, external_id="T2", title="Second", body="Body two.", tags=["T2"]),
    ]


async def _rows(source: str) -> list[KnowledgeEntry]:
    from redcell_core.db import session_scope

    async with session_scope() as s:
        stmt = select(KnowledgeEntry).where(KnowledgeEntry.source == source).order_by(KnowledgeEntry.external_id)
        return list((await s.scalars(stmt)).all())


class TestUpsert:
    async def test_create_then_unchanged(self, source):
        from redcell_core.db import session_scope

        data = {"source": source, "external_id": "A1", "content": "A1 Thing: body", "tags": ["A1"]}
        async with session_scope() as s:
            row, outcome = await memory_repo.upsert_reference(s, data)
            assert outcome == "created" and row.category == "reference"
        async with session_scope() as s:
            _, outcome = await memory_repo.upsert_reference(s, data)
            assert outcome == "unchanged"
        async with session_scope() as s:
            row, outcome = await memory_repo.upsert_reference(s, {**data, "content": "A1 Thing: new body"})
            assert outcome == "updated" and row.content == "A1 Thing: new body"


class TestIngest:
    async def test_no_embed_is_idempotent(self, source):
        first = await ingest_records(_records(source), embed=False)
        assert (first.created, first.updated, first.unchanged, first.embedded) == (2, 0, 0, 0)
        rows = await _rows(source)
        assert [r.external_id for r in rows] == ["T1", "T2"]
        assert all(r.embedding is None for r in rows)
        assert rows[0].content == "T1 First: Body one."
        assert rows[0].license == "CC BY-SA 4.0" and rows[0].url == "https://example.test/1"
        assert rows[0].category == "reference"

        second = await ingest_records(_records(source), embed=False)
        assert (second.created, second.updated, second.unchanged) == (0, 0, 2)
        assert len(await _rows(source)) == 2

    async def test_content_change_updates(self, source):
        await ingest_records(_records(source), embed=False)
        counts = await ingest_records(_records(source, body="Body one, revised."), embed=False)
        assert (counts.created, counts.updated, counts.unchanged) == (0, 1, 1)
        rows = await _rows(source)
        assert rows[0].content == "T1 First: Body one, revised."

    async def test_embeds_only_new_or_changed(self, source):
        calls: list[str] = []

        async def fake_embed(text: str):
            calls.append(text)
            return None if text.startswith("T2") else Embedding([0.1] * 3, "acme/one")

        counts = await ingest_records(_records(source), embedder=fake_embed)
        assert (counts.created, counts.embedded, counts.embed_failed) == (2, 1, 1)
        rows = await _rows(source)
        assert rows[0].embedding is not None and rows[1].embedding is None

        calls.clear()
        counts = await ingest_records(_records(source), embedder=fake_embed)
        assert calls == ["T2 Second: Body two."]
        assert (counts.unchanged, counts.embedded, counts.embed_failed) == (2, 0, 1)

    async def test_default_embedder_is_patchable(self, source, monkeypatch):
        import redcell_core.knowledge_ingest as ki

        label = "acme/one"

        async def fake_default():
            async def embed(text: str):
                return Embedding([0.2] * 4, label)
            return embed, label

        monkeypatch.setattr(ki, "default_embedder", fake_default)
        counts = await ingest_records(_records(source))
        assert counts.embedded == 2
        assert all(r.embedding_model == label for r in await _rows(source))
        assert (await ingest_records(_records(source))).embedded == 0

        label = "acme/two"
        counts = await ingest_records(_records(source))
        assert (counts.embedded, counts.updated) == (2, 2)
        assert all(r.embedding_model == label for r in await _rows(source))

    async def test_duplicate_ids_in_one_batch(self, source):
        recs = _records(source) + [CorpusRecord(source=source, external_id="T1", title="Dup", body="x")]
        counts = await ingest_records(recs, embed=False)
        assert counts.created == 2
