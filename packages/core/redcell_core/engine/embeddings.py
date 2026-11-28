from __future__ import annotations

from ..schemas import LlmSettings

EMBEDDING_MODELS = {
    "openai": "text-embedding-3-small",
    "anthropic": "text-embedding-3-small",
    "openrouter": "openrouter/openai/text-embedding-3-small",
    "ollama": "ollama/nomic-embed-text",
    "google": "gemini/text-embedding-004",
}


def _embedding_model(cfg: LlmSettings) -> str:
    return EMBEDDING_MODELS.get(cfg.provider, "text-embedding-3-small")


async def embed_text(text: str, cfg: LlmSettings) -> list[float] | None:
    import litellm

    try:
        model = _embedding_model(cfg)
        kwargs: dict = {}
        if cfg.api_key:
            kwargs["api_key"] = cfg.api_key
        if cfg.api_base:
            kwargs["api_base"] = cfg.api_base
        resp = await litellm.aembedding(model=model, input=[text], **kwargs)
        return resp["data"][0]["embedding"]
    except Exception:
        return None
