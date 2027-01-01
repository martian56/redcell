import asyncio
import uuid
from types import SimpleNamespace

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import local_embedder, queue, seed
from redcell_core.db import engine, session_scope
from redcell_core.embedding_scores import LOCAL_LABEL, Embedding
from redcell_core.engine import embeddings
from redcell_core.models import ProviderCredential
from redcell_core.repositories import memory as memory_repo
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import settings as settings_repo

VECTOR = [0.1] * 1536
SMALL = {"mode": "provider", "provider": "openrouter", "model": "openai/text-embedding-3-small"}


def _db(coro):
    async def go():
        await engine.dispose(close=False)
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.fixture(autouse=True)
def restore_settings():
    async def save():
        await seed.bootstrap()
        async with session_scope() as s:
            return (await settings_repo.get(s)).llm

    async def restore(llm):
        async with session_scope() as s:
            (await settings_repo.get(s)).llm = llm
            await creds_repo.delete(s, "openrouter")

    llm = _db(save())
    yield
    _db(restore(llm))


@pytest.fixture
def embedding_calls(monkeypatch):
    calls = []

    async def aembedding(**kwargs):
        calls.append(kwargs)
        return {"data": [{"embedding": VECTOR} for _ in kwargs["input"]]}

    async def load():
        return SimpleNamespace(aembedding=aembedding)

    monkeypatch.setattr(embeddings, "load_litellm", load)
    return calls


@pytest.fixture
def jobs(monkeypatch):
    seen = []

    async def enqueue(func, *args, job_id=None):
        seen.append(func)

    monkeypatch.setattr(queue, "enqueue", enqueue)
    return seen


@pytest.fixture
def client():
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


def _choose(client, embedding):
    body = client.get("/api/v1/settings").json()
    body["llm"]["embedding"] = embedding
    r = client.post("/api/v1/settings", json=body)
    assert r.status_code == 200
    return r.json()["llm"]["embedding"]


def _key(client, key="sk-stored"):
    assert client.post("/api/v1/provider-keys", json={"providerId": "openrouter", "apiKey": key}).status_code == 200


async def _add_memory(summary, embedding):
    async with session_scope() as s:
        return (await memory_repo.create_memory(s, {
            "session_id": "ses-memsearch", "run_id": "run-memsearch", "summary": summary,
            "category": summary, "tags": [], "embedding": embedding,
        })).id


async def _remove_memory(mid):
    async with session_scope() as s:
        await s.delete(await s.get(memory_repo.EngagementMemory, mid))


@pytest.fixture
def memory():
    made = []

    def add(embedding=None):
        tag = f"memsearch-{uuid.uuid4().hex[:8]}"
        made.append(_db(_add_memory(tag, embedding)))
        return tag

    yield add
    for mid in made:
        _db(_remove_memory(mid))


def test_search_embeds_with_the_chosen_model_and_its_stored_key(memory, embedding_calls, jobs):
    tag = memory(Embedding(VECTOR, "openai/text-embedding-3-small"))
    with TestClient(app) as c:
        c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
        _key(c)
        _choose(c, SMALL)
        r = c.post("/api/v1/memory/search", json={"query": "sql injection", "category": tag})
    assert r.status_code == 200 and [m["summary"] for m in r.json()] == [tag]
    [call] = embedding_calls
    assert (call["model"], call["input"], call["api_key"]) == (
        "openrouter/openai/text-embedding-3-small", ["sql injection"], "sk-stored")


def test_search_falls_back_to_keywords_when_nothing_can_embed(memory):
    tag = memory()
    with TestClient(app) as c:
        c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
        r = c.post("/api/v1/memory/search", json={"query": tag, "category": tag})
    assert r.status_code == 200 and [m["summary"] for m in r.json()] == [tag]


@pytest.mark.parametrize("limit", [-1, 0, 501])
def test_search_refuses_a_limit_out_of_range(client, limit):
    r = client.post("/api/v1/memory/search", json={"query": "sql injection", "limit": limit})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "limit"]


def test_the_default_is_automatic_with_the_local_model(client):
    _choose(client, {"mode": "automatic"})
    status = client.get("/api/v1/capabilities/embeddings").json()
    assert status["configured"]["mode"] == "automatic"
    assert status["effective"]["provider"] == "local" and status["effective"]["dimension"] == 384
    assert not any(o["provider"] == "openrouter" for o in status["options"])


def test_models_of_keyed_providers_are_listed_with_price_and_dimension(client, jobs):
    _key(client)
    options = client.get("/api/v1/capabilities/embeddings").json()["options"]
    small = next(o for o in options if (o["provider"], o["model"]) == ("openrouter", "openai/text-embedding-3-small"))
    assert (small["priceNote"], small["dimension"]) == ("$0.02 per million tokens", 1536)


def test_changing_the_model_starts_indexing_and_saving_it_again_does_not(client, jobs):
    _choose(client, {"mode": "automatic"})
    _key(client)
    jobs.clear()
    assert _choose(client, SMALL) == SMALL
    assert jobs == ["reindex_embeddings"]
    _choose(client, SMALL)
    assert jobs == ["reindex_embeddings"]
    assert client.get("/api/v1/capabilities/embeddings").json()["effective"]["model"] == SMALL["model"]


def test_adding_the_missing_key_starts_indexing(client, jobs):
    _choose(client, SMALL)
    status = client.get("/api/v1/capabilities/embeddings").json()
    assert not status["available"] and "no API key" in status["reason"]
    jobs.clear()
    _key(client)
    assert jobs == ["reindex_embeddings"]


async def _break_key():
    async with session_scope() as s:
        (await s.get(ProviderCredential, "openrouter")).api_key_enc = "written with another secret key"


def test_settings_and_a_new_key_are_saved_when_the_stored_key_cannot_be_read(client, jobs):
    _key(client)
    _choose(client, SMALL)
    client.portal.call(_break_key)
    jobs.clear()
    assert _choose(client, SMALL) == SMALL
    assert jobs == []
    status = client.get("/api/v1/capabilities/embeddings").json()
    assert not status["available"] and "cannot be read" in status["reason"]
    assert client.get("/api/v1/memory/index").json()["available"] is False
    _key(client, "sk-new")
    assert jobs == ["reindex_embeddings"]


def test_settings_are_saved_when_the_queue_is_down(client, monkeypatch):
    async def down(func, *args, job_id=None):
        raise ConnectionError("redis is down")

    _choose(client, {"mode": "automatic"})
    monkeypatch.setattr(queue, "enqueue", down)
    assert _choose(client, SMALL) == SMALL


def test_the_index_counts_only_vectors_of_the_model_in_use(client, memory, monkeypatch):
    monkeypatch.setattr(local_embedder.embedder, "problem", None)
    _choose(client, {"mode": "local"})
    before = client.get("/api/v1/memory/index").json()
    memory(Embedding([0.1, 0.2], LOCAL_LABEL))
    memory(Embedding(VECTOR, "openai/text-embedding-3-small"))
    after = client.get("/api/v1/memory/index").json()
    assert after["total"] - before["total"] == 2 and after["indexed"] - before["indexed"] == 1
    assert after["model"] == "sentence-transformers/all-MiniLM-L6-v2"
