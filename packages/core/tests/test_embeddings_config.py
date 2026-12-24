from types import SimpleNamespace

from redcell_core.engine import embeddings
from redcell_core.schemas import LlmSettings


async def test_a_run_never_sends_the_key_of_a_provider_without_embeddings(monkeypatch):
    async def default_config():
        return LlmSettings(provider="anthropic", api_key="sk-default")

    monkeypatch.setattr(embeddings, "default_config", default_config)
    assert await embeddings.run_config(LlmSettings(provider="moonshot", api_key="sk-run")) is None


async def test_a_run_uses_its_own_provider_or_the_default_one(monkeypatch):
    default = LlmSettings(provider="openrouter", api_key="sk-default")

    async def default_config():
        return default

    monkeypatch.setattr(embeddings, "default_config", default_config)
    own = LlmSettings(provider="openai", api_key="sk-run")
    assert await embeddings.run_config(own) is own
    assert await embeddings.run_config(LlmSettings(provider="groq", api_key="sk-run")) is default
    assert await embeddings.run_config(None) is default


async def test_a_vector_that_does_not_fit_the_column_counts_as_no_embedding(monkeypatch):
    async def aembedding(**kwargs):
        return {"data": [{"embedding": [0.1] * 768}]}

    async def load():
        return SimpleNamespace(aembedding=aembedding)

    monkeypatch.setattr(embeddings, "load_litellm", load)
    assert await embeddings.embed_text("x", LlmSettings(provider="google", api_key="k")) is None
