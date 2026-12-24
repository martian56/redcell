from __future__ import annotations

from ..db import session_scope
from ..schemas import LlmSettings
from .llm import load_litellm

EMBEDDING_MODELS = {
    "openai": "text-embedding-3-small",
    "anthropic": "text-embedding-3-small",
    "openrouter": "openrouter/openai/text-embedding-3-small",
    "ollama": "ollama/nomic-embed-text",
    "google": "gemini/text-embedding-004",
}
EMBEDDING_DIMENSIONS = 1536
EMBEDS_WITH_OWN_KEY = ("openai", "openrouter", "google")


def _embedding_model(cfg: LlmSettings) -> str:
    return EMBEDDING_MODELS.get(cfg.provider, "text-embedding-3-small")


async def embed_text(text: str, cfg: LlmSettings) -> list[float] | None:
    litellm = await load_litellm()

    try:
        model = _embedding_model(cfg)
        kwargs: dict = {}
        if cfg.api_key:
            kwargs["api_key"] = cfg.api_key
        if cfg.api_base:
            kwargs["api_base"] = cfg.api_base
        resp = await litellm.aembedding(model=model, input=[text], **kwargs)
        vector = resp["data"][0]["embedding"]
        return vector if len(vector) == EMBEDDING_DIMENSIONS else None
    except Exception:
        return None


async def default_config() -> LlmSettings:
    """The default provider from Settings, with its stored key only when that key belongs to its endpoint."""
    from ..repositories import provider_credentials as creds_repo
    from ..repositories import settings as settings_repo

    async with session_scope() as s:
        row = await settings_repo.get(s)
        cfg = LlmSettings(**row.llm) if row.llm else LlmSettings()
        if cfg.provider in EMBEDS_WITH_OWN_KEY:
            api_key, api_base = await creds_repo.get_secret(s, cfg.provider)
            if api_key and (not cfg.api_base or cfg.api_base == api_base):
                cfg.api_key, cfg.api_base = api_key, api_base
    return cfg


def _can_embed(cfg: LlmSettings) -> bool:
    if cfg.provider == "custom":
        return bool(cfg.api_base)
    return cfg.provider in EMBEDS_WITH_OWN_KEY and bool(cfg.api_key)


async def run_config(cfg: LlmSettings | None) -> LlmSettings | None:
    """What a run embeds with: its own provider when that offers embeddings, else the default one, else nothing."""
    if cfg is not None and _can_embed(cfg):
        return cfg
    fallback = await default_config()
    return fallback if _can_embed(fallback) else None
