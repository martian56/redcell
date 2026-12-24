import importlib

import pytest
import redis.asyncio as redis
from redcell_core import cache, local_embedder, reindex
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.embedding_scores import LOCAL_LABEL, Embedding
from redcell_core.engine import embeddings
from redcell_core.engine.embeddings import EmbeddingTarget
from redcell_core.models.memory import EngagementMemory, KnowledgeEntry
from redcell_core.repositories import memory as memory_repo
from sqlalchemy import delete, func, select, text

OTHER = EmbeddingTarget("openai", "text-embedding-3-small", api_key="k")


@pytest.fixture(autouse=True)
async def clean(monkeypatch):
    client = redis.from_url(settings.redis_url, decode_responses=True)
    monkeypatch.setattr(cache, "_r", client)

    async def wipe():
        await client.delete(reindex.LOCK, *map(embeddings.problem_key, (OTHER, embeddings.local_target())))
        async with session_scope() as s:
            await s.execute(delete(KnowledgeEntry))
            await s.execute(delete(EngagementMemory))

    await wipe()
    yield client
    await wipe()
    await client.aclose()


@pytest.fixture
def model(monkeypatch):
    class Fake:
        target = embeddings.local_target()
        calls: list[list[str]] = []
        fail_after = None

    fake = Fake()
    fake.calls = []

    async def target_for(s):
        return fake.target

    async def active_target():
        return fake.target

    async def embed_texts(texts, target=None):
        if fake.fail_after is not None and len(fake.calls) >= fake.fail_after:
            return None
        fake.calls.append(list(texts))
        size = 3 if target.provider == "local" else 5
        return [Embedding([1.0] * size, target.label) for _ in texts]

    monkeypatch.setattr(embeddings, "target_for", target_for)
    monkeypatch.setattr(embeddings, "active_target", active_target)
    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    monkeypatch.setattr(reindex, "MAX_PAUSE", 0)
    monkeypatch.setattr(reindex, "embedder", local_embedder.LocalEmbedder())
    return fake


async def _fill(knowledge=0, memories=0, embedding=None):
    async with session_scope() as s:
        for i in range(knowledge):
            await memory_repo.create_knowledge(s, {"content": f"lesson {i}", "embedding": embedding})
        for i in range(memories):
            await memory_repo.create_memory(s, {"session_id": "s", "run_id": "r", "summary": f"run {i}",
                                                "embedding": embedding})


async def _counts(model_label):
    async with session_scope() as s:
        return await memory_repo.index_counts(s, model_label)


async def test_rows_without_a_vector_are_indexed_in_batches(model):
    await _fill(knowledge=20, memories=15)
    assert await reindex.reindex() == 35
    assert await _counts(LOCAL_LABEL) == (35, 35)
    assert [len(c) for c in model.calls] == [16, 16, 3]
    assert await reindex.reindex() == 0 and len(model.calls) == 3


async def test_another_model_marks_every_row_for_indexing(model):
    await _fill(knowledge=3, memories=1)
    await reindex.reindex()
    model.target = OTHER
    assert await _counts(OTHER.label) == (4, 0)
    assert await reindex.reindex() == 4
    assert await _counts(OTHER.label) == (4, 4) and await _counts(LOCAL_LABEL) == (4, 0)
    async with session_scope() as s:
        lengths = set((await s.scalars(select(func.vector_dims(KnowledgeEntry.embedding)))).all())
    assert lengths == {5}


async def test_a_job_that_was_cut_short_goes_on_where_it_stopped(model):
    await _fill(knowledge=40)
    model.fail_after = 1
    assert await reindex.reindex() == 16
    assert await _counts(LOCAL_LABEL) == (40, 16)
    assert await reindex.problem(model.target)
    model.fail_after = None
    assert await reindex.reindex() == 24
    assert sum(len(c) for c in model.calls) == 40
    assert await reindex.problem(model.target) == ""


async def test_a_model_change_during_the_job_is_picked_up(model, monkeypatch):
    await _fill(knowledge=20)
    store = memory_repo.store_embedding

    async def switch(s, row, embedding):
        model.target = OTHER
        return await store(s, row, embedding)

    monkeypatch.setattr(memory_repo, "store_embedding", switch)
    await reindex.reindex()
    assert await _counts(OTHER.label) == (20, 20)


async def test_only_one_job_works_at_a_time(model, clean):
    await _fill(knowledge=2)
    await clean.set(reindex.LOCK, '"someone"', ex=60)
    assert await reindex.running()
    assert await reindex.reindex() == 0 and model.calls == []
    await clean.delete(reindex.LOCK)
    assert await reindex.reindex() == 2
    assert not await reindex.running()


async def test_a_text_the_provider_refuses_does_not_hold_up_the_rest(model, monkeypatch):
    model.target = OTHER
    await _fill(knowledge=5)

    async def embed_texts(texts, target=None):
        if "lesson 3" in texts:
            return None
        return [Embedding([1.0], target.label) for _ in texts]

    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    await reindex.reindex()
    assert await _counts(OTHER.label) == (5, 4)


async def test_texts_the_provider_refuses_never_block_the_entries_after_them(model, monkeypatch):
    model.target = OTHER
    async with session_scope() as s:
        for i in range(20):
            await memory_repo.create_knowledge(s, {"id": f"ke-{i:02}", "content": f"{'bad' if i < 17 else 'good'} {i}"})

    async def embed_texts(texts, target=None):
        if any(t.startswith("bad") for t in texts):
            return None
        return [Embedding([1.0], target.label) for _ in texts]

    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    assert await reindex.reindex() == 3
    assert await _counts(OTHER.label) == (20, 3)
    assert await reindex.problem(OTHER) == ""


async def test_a_provider_that_is_down_is_given_up_after_a_few_requests(model, monkeypatch):
    model.target = OTHER
    await _fill(knowledge=20)
    calls = []

    async def embed_texts(texts, target=None):
        calls.append(texts)

    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    assert await reindex.reindex() == 0
    assert len(calls) == 4
    assert await reindex.problem(OTHER) == "the provider did not answer"


async def test_a_later_success_clears_the_reported_failure(monkeypatch):
    target = embeddings.local_target()
    working = local_embedder.LocalEmbedder(lambda: lambda texts: [[1.0] for _ in texts], idle_seconds=0)
    monkeypatch.setattr(local_embedder, "embedder", working)
    monkeypatch.setattr(reindex, "embedder", working)
    await reindex._report(target)
    assert await reindex.problem(target)
    assert await embeddings.embed_texts(["a"], target)
    assert await reindex.problem(target) == ""


async def test_a_success_of_one_model_keeps_the_failure_of_another(monkeypatch):
    monkeypatch.setattr(local_embedder, "embedder", local_embedder.LocalEmbedder(
        lambda: lambda texts: [[1.0] for _ in texts], idle_seconds=0))
    await reindex._report(OTHER)
    assert await embeddings.embed_texts(["a"], embeddings.local_target())
    assert await reindex.problem(OTHER) == "the provider did not answer"


async def test_the_lock_is_renewed_before_each_text_that_goes_alone(model, monkeypatch, clean):
    model.target = OTHER
    await _fill(knowledge=6)
    left = []

    async def embed_texts(texts, target=None):
        left.append(await clean.ttl(reindex.LOCK))
        await clean.expire(reindex.LOCK, 30)
        return None if "lesson 3" in texts else [Embedding([1.0], target.label) for _ in texts]

    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    await reindex.reindex()
    assert len(left) > 7 and min(left) > 30


async def test_a_job_that_lost_the_lock_stops_between_texts(model, monkeypatch, clean):
    model.target = OTHER
    await _fill(knowledge=6)
    calls = []

    async def embed_texts(texts, target=None):
        calls.append(texts)
        if len(calls) == 3:
            await clean.set(reindex.LOCK, '"someone"', ex=60)
        return None if len(texts) > 1 else [Embedding([1.0], target.label)]

    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    await reindex.reindex()
    assert len(calls) == 3
    assert await clean.get(reindex.LOCK) == '"someone"'


async def test_text_changed_while_it_was_embedded_waits_for_the_next_round(model):
    await _fill(knowledge=1)
    async with session_scope() as s:
        [row] = await memory_repo.next_unindexed(s, LOCAL_LABEL, (0, ""), 5)
        await memory_repo.update_knowledge(s, row.id, {"content": "edited", "embedding": None})
        assert not await memory_repo.store_embedding(s, row, Embedding([1.0], LOCAL_LABEL))


async def test_the_reason_of_a_failed_local_model_is_reported(model, monkeypatch):
    def load():
        raise local_embedder.Unavailable("only 90 MB of memory is free")

    now = [1000.0]
    broken = local_embedder.LocalEmbedder(load, clock=lambda: now[0])
    monkeypatch.setattr(reindex, "embedder", broken)
    with pytest.raises(local_embedder.Unavailable):
        await broken.embed(["a"])
    assert await reindex.problem(model.target) == "only 90 MB of memory is free"
    now[0] += local_embedder.RETRY_SECONDS + 1
    assert await reindex.problem(model.target) == ""


async def test_queries_never_compare_vectors_of_different_models():
    small, big = Embedding([1.0, 0.0], LOCAL_LABEL), Embedding([1.0, 0.0, 0.0], OTHER.label)
    async with session_scope() as s:
        mine = await memory_repo.create_knowledge(s, {"content": "first text", "embedding": small})
        theirs = await memory_repo.create_knowledge(s, {"content": "second text", "embedding": big})
        same_length = await memory_repo.create_knowledge(
            s, {"content": "third text", "embedding": Embedding([1.0, 0.0], "acme/other")})
        await memory_repo.create_memory(s, {"session_id": "s", "run_id": "r", "summary": "x", "embedding": big})
        assert [r.id for r in await memory_repo.relevant_knowledge(s, "nothing shared", small)] == [mine.id]
        assert [r.id for r in await memory_repo.search_knowledge(s, "nothing shared", big)] == [theirs.id]
        assert await memory_repo.relevant_memories(s, small, "s") == []
        assert [m.session_id for m in await memory_repo.relevant_memories(s, big, "s")] == ["s"]
        assert await memory_repo.relevant_memories(s, big, "another-session") == []
        duplicate = await memory_repo.find_duplicate(s, "a new text", small, "technique")
        assert duplicate.id == mine.id != same_length.id
        odd = Embedding([1.0, 0.0, 0.0, 0.0], LOCAL_LABEL)
        assert await memory_repo.search_knowledge(s, "nothing shared", odd) == []


async def test_rows_that_wait_for_a_vector_are_found_by_keywords():
    async with session_scope() as s:
        near = await memory_repo.create_knowledge(s, {"content": "a", "embedding": Embedding([1.0, 0.0], LOCAL_LABEL)})
        far = await memory_repo.create_knowledge(s, {"content": "b", "embedding": Embedding([0.0, 1.0], LOCAL_LABEL)})
        waiting = await memory_repo.create_knowledge(
            s, {"content": "sqlmap against mysql", "embedding": Embedding([1.0] * 5, OTHER.label)})
        found = await memory_repo.search_knowledge(s, "sqlmap mysql", Embedding([1.0, 0.0], LOCAL_LABEL))
        assert [r.id for r in found] == [near.id, waiting.id, far.id]
        assert [r.id for r in await memory_repo.search_knowledge(s, "sqlmap mysql", None)] == [waiting.id]


async def test_the_migration_leaves_old_vectors_unlabelled_and_can_be_undone():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    step = importlib.import_module("redcell_core.alembic.versions.c1d2e3f4a5b6_embedding_model_label")
    vector = "[" + ",".join(["0.1"] * 1536) + "]"

    def run(connection, action):
        with Operations.context(MigrationContext.configure(connection)):
            action()

    async with engine.connect() as c:
        await c.execute(text("CREATE SCHEMA migration_check"))
        await c.execute(text("SET LOCAL search_path TO migration_check, public"))
        for statement in (
            "CREATE TABLE knowledge_entries (id varchar, embedding vector(1536))",
            "CREATE TABLE engagement_memories (id varchar, embedding vector(1536))",
            f"INSERT INTO knowledge_entries VALUES ('a', '{vector}'), ('b', NULL)",
        ):
            await c.execute(text(statement))
        await c.run_sync(run, step.upgrade)
        rows = (await c.execute(text("SELECT id, embedding_model FROM knowledge_entries ORDER BY id"))).all()
        assert [tuple(r) for r in rows] == [("a", None), ("b", None)]
        await c.execute(text("INSERT INTO knowledge_entries VALUES ('c', '[1,2,3]', 'local/x'), "
                             f"('d', '{vector}', 'acme/other'), ('e', '{vector}', 'openai/text-embedding-3-small')"))
        await c.run_sync(run, step.downgrade)
        kept = (await c.execute(text("SELECT id FROM knowledge_entries WHERE embedding IS NOT NULL ORDER BY id"))).scalars().all()
        assert kept == ["a", "e"]
        await c.rollback()


def test_there_is_one_migration_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from redcell_core import cli

    config = Config()
    config.set_main_option("script_location", str(cli._CORE_DIR / "redcell_core" / "alembic"))
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1
