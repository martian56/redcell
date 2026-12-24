import asyncio
import uuid
from types import SimpleNamespace

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.engine import embeddings
from redcell_core.repositories import memory as memory_repo
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import settings as settings_repo

VECTOR = [0.1] * 1536


def _db(coro):
    async def go():
        await engine.dispose(close=False)
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.fixture
def embedding_calls(monkeypatch):
    calls = []

    async def aembedding(**kwargs):
        calls.append(kwargs)
        if not kwargs.get("api_key"):
            raise RuntimeError("No cookie auth credentials found")
        return {"data": [{"embedding": VECTOR}]}

    async def load():
        return SimpleNamespace(aembedding=aembedding)

    monkeypatch.setattr(embeddings, "load_litellm", load)
    return calls


@pytest.fixture
def configure():
    saved = {}

    async def apply(provider, key, api_base=None, llm_key="", llm_base=""):
        await seed.bootstrap()
        async with session_scope() as s:
            cfg = await settings_repo.get(s)
            saved.setdefault("llm", cfg.llm)
            saved.setdefault("providers", set()).add(provider)
            cfg.llm = {"provider": provider, "model": "m", "api_key": llm_key, "api_base": llm_base}
            await creds_repo.delete(s, provider)
            if key:
                await creds_repo.set_key(s, provider, key, api_base)

    async def restore():
        async with session_scope() as s:
            (await settings_repo.get(s)).llm = saved["llm"]
            for provider in saved["providers"]:
                await creds_repo.delete(s, provider)

    yield lambda *args: _db(apply(*args))
    _db(restore())


async def _add_memory(summary):
    async with session_scope() as s:
        row = await memory_repo.create_memory(s, {
            "session_id": "ses-memsearch", "run_id": "run-memsearch", "summary": summary,
            "category": summary, "tags": [], "embedding": VECTOR,
        })
        return row.id


async def _remove_memory(mid):
    async with session_scope() as s:
        await s.delete(await s.get(memory_repo.EngagementMemory, mid))


def _login(c):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


def test_search_embeds_with_the_stored_provider_key(configure, embedding_calls):
    configure("openrouter", "sk-stored")
    tag = f"memsearch-{uuid.uuid4().hex[:8]}"
    mid = _db(_add_memory(tag))
    try:
        with TestClient(app) as c:
            _login(c)
            r = c.post("/api/v1/memory/search", json={"query": "sql injection", "category": tag})
    finally:
        _db(_remove_memory(mid))
    assert r.status_code == 200
    assert [m["summary"] for m in r.json()] == [tag]
    assert embedding_calls == [{"model": "openrouter/openai/text-embedding-3-small", "input": ["sql injection"],
                                "api_key": "sk-stored"}]


def test_search_reports_a_failed_embedding(configure, embedding_calls):
    configure("openrouter", "")
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/memory/search", json={"query": "sql injection"})
    assert r.status_code == 503
    assert r.json()["detail"].startswith("Search is unavailable")


PROXY = "https://proxy.test/v1"
OTHER = "https://other.test/v1"


@pytest.mark.parametrize("stored_base, llm_key, llm_base, sent_key, sent_base", [
    (None, "", "", "sk-stored", None),
    (None, "sk-settings", None, "sk-stored", None),
    (PROXY, "", PROXY, "sk-stored", PROXY),
    (PROXY, "", "", "sk-stored", PROXY),
    (PROXY, "sk-settings", None, "sk-stored", PROXY),
    (None, "sk-settings", PROXY, "sk-settings", PROXY),
    (None, "", PROXY, None, PROXY),
    (OTHER, "sk-settings", PROXY, "sk-settings", PROXY),
    (OTHER, "", PROXY, None, PROXY),
])
def test_a_stored_key_only_goes_to_its_own_endpoint(
        configure, embedding_calls, stored_base, llm_key, llm_base, sent_key, sent_base):
    configure("openai", "sk-stored", stored_base, llm_key, llm_base)
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/memory/search", json={"query": "sql injection"})
    assert r.status_code == (200 if sent_key else 503)
    assert "sk-" not in r.text
    assert [(call.get("api_key"), call.get("api_base")) for call in embedding_calls] == [(sent_key, sent_base)]


def test_a_provider_without_embeddings_never_sends_its_key(configure, embedding_calls):
    configure("anthropic", "sk-stored")
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/memory/search", json={"query": "sql injection"})
    assert r.status_code == 503
    assert "sk-stored" not in r.text
    assert all("api_key" not in call for call in embedding_calls)
