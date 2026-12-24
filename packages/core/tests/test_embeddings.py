import asyncio
from types import SimpleNamespace

import pytest
from redcell_core import local_embedder
from redcell_core.db import session_scope
from redcell_core.embedding_scores import LOCAL_LABEL
from redcell_core.engine import embeddings
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.schemas import EmbeddingChoice, LlmSettings

PROXY = "https://proxy.test/v1"


@pytest.fixture
async def choose():
    async with session_scope() as s:
        saved = dict((await settings_repo.get(s)).llm)
    keyed = set()

    async def apply(embedding=None, keys=None, **llm):
        async with session_scope() as s:
            row = await settings_repo.get(s)
            row.llm = {**LlmSettings(provider="moonshot", model="m").model_dump(), **llm,
                       "embedding": embedding or {"mode": "automatic"}}
            for provider, (key, base) in (keys or {}).items():
                keyed.add(provider)
                await creds_repo.set_key(s, provider, key, base)

    yield apply
    async with session_scope() as s:
        (await settings_repo.get(s)).llm = saved
        for provider in keyed:
            await creds_repo.delete(s, provider)


@pytest.fixture
def requests(monkeypatch):
    calls = []

    async def aembedding(**kwargs):
        calls.append(kwargs)
        return {"data": [{"embedding": [0.5] * 768} for _ in kwargs["input"]]}

    async def load():
        return SimpleNamespace(aembedding=aembedding)

    monkeypatch.setattr(embeddings, "load_litellm", load)
    return calls


@pytest.fixture
def local(monkeypatch):
    seen = []

    def encode(texts):
        seen.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(local_embedder, "embedder", local_embedder.LocalEmbedder(lambda: encode, idle_seconds=0))
    return seen


def _provider(provider, model):
    return {"mode": "provider", "provider": provider, "model": model}


@pytest.mark.parametrize("mode", ["automatic", "local"])
async def test_automatic_and_local_use_the_local_model_even_with_keys(choose, requests, local, mode):
    await choose({"mode": mode}, {"openai": ("sk-stored", None)})
    vector = await embeddings.embed_text("sql injection")
    assert vector == ([1.0, 0.0], LOCAL_LABEL)
    assert local == ["sql injection"] and requests == []


async def test_a_chosen_provider_model_may_have_any_length(choose, requests):
    await choose(_provider("google", "gemini-embedding-001"), {"google": ("g-key", None)})
    vector = await embeddings.embed_text("sql injection")
    assert len(vector.values) == 768 and vector.model == "google/gemini-embedding-001"
    [call] = requests
    assert (call["model"], call["input"], call["api_key"]) == ("gemini/gemini-embedding-001", ["sql injection"], "g-key")


@pytest.mark.parametrize("stored, llm, sent", [
    (("sk-stored", None), {}, ("sk-stored", None)),
    (("sk-stored", PROXY), {}, ("sk-stored", PROXY)),
    (("sk-stored", None), {"api_key": "sk-settings", "api_base": PROXY}, ("sk-stored", None)),
    (None, {"api_key": "sk-settings", "api_base": PROXY}, ("sk-settings", PROXY)),
])
async def test_a_key_only_goes_to_its_own_endpoint(choose, requests, stored, llm, sent):
    await choose(_provider("openai", "text-embedding-3-small"), {"openai": stored} if stored else {},
                 provider="openai", **llm)
    await embeddings.embed_text("x")
    assert [(c.get("api_key"), c.get("api_base")) for c in requests] == [sent]


async def test_a_provider_without_a_key_is_not_called(choose, requests):
    await choose(_provider("openai", "text-embedding-3-small"), provider="moonshot", api_key="sk-other")
    target = await embeddings.active_target()
    assert not target.ready and "no API key" in target.reason
    assert await embeddings.embed_text("x") is None and requests == []


async def test_nothing_raises_when_the_model_cannot_be_used(choose, monkeypatch):
    def broken():
        raise local_embedder.Unavailable("no files")

    await choose()
    monkeypatch.setattr(local_embedder, "embedder", local_embedder.LocalEmbedder(broken))
    assert await embeddings.embed_texts(["a", "b"]) is None

    async def no_library():
        raise ImportError("litellm")

    await choose(_provider("openai", "text-embedding-3-small"), {"openai": ("k", None)})
    monkeypatch.setattr(embeddings, "load_litellm", no_library)
    assert await embeddings.embed_text("x") is None


async def test_long_text_is_cut_to_what_the_model_reads(choose, requests, local):
    await choose()
    await embeddings.embed_text("a" * 50_000)
    assert len(local[0]) == embeddings.MAX_CHARS
    await choose(_provider("openrouter", "thenlper/gte-base"), {"openrouter": ("k", None)})
    await embeddings.embed_text("a" * 50_000)
    assert len(requests[0]["input"][0]) == 512 * embeddings.CHARS_PER_TOKEN


@pytest.mark.parametrize("fails", [False, True])
async def test_vectors_are_returned_when_redis_does_not_answer(choose, local, monkeypatch, fails):
    async def drop(key):
        if fails:
            raise ConnectionError("redis is down")
        await asyncio.Event().wait()

    await choose()
    monkeypatch.setattr(embeddings.cache, "drop", drop)
    monkeypatch.setattr(embeddings, "CLEANUP_TIMEOUT", 0.05, raising=False)
    async with asyncio.timeout(10):
        assert await embeddings.embed_text("sql injection") == ([1.0, 0.0], LOCAL_LABEL)


def test_a_provider_choice_without_a_model_counts_as_automatic():
    assert not EmbeddingChoice(mode="provider").uses_provider
    assert LlmSettings().embedding.mode == "automatic"


@pytest.mark.parametrize("stored, sent", [(("", "http://embed.test:11434"), "http://embed.test:11434"),
                                          (None, "http://chat.test:11434")])
async def test_a_stored_endpoint_without_a_key_is_kept_for_a_keyless_provider(choose, requests, stored, sent):
    await choose(_provider("ollama", "nomic-embed-text"), {"ollama": stored} if stored else {},
                 provider="ollama", api_base="http://chat.test:11434")
    await embeddings.embed_text("x")
    assert [c.get("api_base") for c in requests] == [sent]
