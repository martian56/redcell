"""Turns text into vectors with the model chosen in Settings: the local one, or one from a provider."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Sequence
from dataclasses import dataclass

from cryptography.fernet import InvalidToken

from .. import cache, embed_model, local_embedder, model_caps
from ..db import session_scope
from ..embedding_scores import LOCAL, LOCAL_LABEL, Embedding, label
from ..logs import get_logger
from ..schemas import EmbeddingChoice, LlmSettings
from .llm import _PREFIX, load_litellm

MAX_CHARS = 8000
CHARS_PER_TOKEN = 3
MAX_VALUES = 16000
PROVIDER_TIMEOUT = 30.0
CLEANUP_TIMEOUT = 1.0
KEYLESS = frozenset({"ollama"})
WARN_EVERY = 600.0

_log = get_logger("engine.embeddings")
_warned: dict[str, float] = {}


@dataclass(frozen=True)
class EmbeddingTarget:
    """The model that embeds now. `reason` says why it cannot, when it cannot."""

    provider: str
    model: str
    api_key: str = ""
    api_base: str | None = None
    reason: str = ""

    @property
    def label(self) -> str:
        return LOCAL_LABEL if self.provider == LOCAL else label(self.provider, self.model)

    @property
    def ready(self) -> bool:
        return not self.reason


def problem_key(target: EmbeddingTarget) -> str:
    """Where the last failure of a model is kept, apart from those of other models."""
    return f"redcell:embed:problem:{target.label}"


def local_target() -> EmbeddingTarget:
    return EmbeddingTarget(LOCAL, embed_model.NAME)


async def _provider_target(s, choice: EmbeddingChoice, llm: LlmSettings) -> EmbeddingTarget:
    """A stored key goes only to the endpoint it was stored with."""
    from ..repositories import provider_credentials as creds_repo

    try:
        api_key, api_base = await creds_repo.get_secret(s, choice.provider)
    except InvalidToken:
        return EmbeddingTarget(choice.provider, choice.model,
                               reason=f"the stored API key for {choice.provider} cannot be read, save it again")
    keeps_endpoint = choice.provider in KEYLESS and api_base
    if not api_key and not keeps_endpoint and choice.provider == llm.provider:
        api_key, api_base = llm.api_key, llm.api_base or None
    reason = "" if api_key or choice.provider in KEYLESS else f"{choice.model} has no API key"
    return EmbeddingTarget(choice.provider, choice.model, api_key, api_base, reason)


async def target_for(s) -> EmbeddingTarget:
    from ..repositories import settings as settings_repo

    row = await settings_repo.get(s)
    llm = LlmSettings(**row.llm) if row.llm else LlmSettings()
    if llm.embedding.uses_provider:
        return await _provider_target(s, llm.embedding, llm)
    return local_target()


async def active_target() -> EmbeddingTarget:
    async with session_scope() as s:
        return await target_for(s)


def _clip(text: str, target: EmbeddingTarget) -> str:
    context = None if target.provider == LOCAL else model_caps.caps(target.provider, target.model).context
    return text[:min(MAX_CHARS, context * CHARS_PER_TOKEN) if context else MAX_CHARS] or " "


async def _from_provider(texts: list[str], target: EmbeddingTarget) -> list[list[float]]:
    litellm = await load_litellm()
    prefix = _PREFIX.get(target.provider, "")
    kwargs: dict = {"timeout": PROVIDER_TIMEOUT}
    if target.api_key:
        kwargs["api_key"] = target.api_key
    if target.api_base:
        kwargs["api_base"] = target.api_base
    resp = await litellm.aembedding(model=prefix + target.model, input=texts, **kwargs)
    vectors = [item["embedding"] for item in resp["data"]]
    if len(vectors) != len(texts) or not all(0 < len(v) <= MAX_VALUES for v in vectors):
        raise ValueError("the provider returned vectors that do not fit the request")
    return vectors


def _warn(target: EmbeddingTarget, why: str) -> None:
    now = time.monotonic()
    if now - _warned.get(target.label, -WARN_EVERY) >= WARN_EVERY:
        _warned[target.label] = now
        _log.warning("could not embed text with %s, so knowledge is matched by keywords: %s", target.label, why)


async def embed_texts(texts: Sequence[str], target: EmbeddingTarget | None = None) -> list[Embedding] | None:
    """One vector for each text, or None when the model cannot be used right now."""
    target = target or await active_target()
    if not target.ready:
        _warn(target, target.reason)
        return None
    clipped = [_clip(t, target) for t in texts]
    try:
        if target.provider == LOCAL:
            vectors = await local_embedder.embedder.embed(clipped)
        else:
            vectors = await _from_provider(clipped, target)
    except local_embedder.Unavailable:
        return None
    except Exception as exc:
        _warn(target, type(exc).__name__)
        return None
    with contextlib.suppress(Exception):
        async with asyncio.timeout(CLEANUP_TIMEOUT):
            await cache.drop(problem_key(target))
    return [Embedding(v, target.label) for v in vectors]


async def embed_text(text: str, target: EmbeddingTarget | None = None) -> Embedding | None:
    found = await embed_texts([text], target)
    return found[0] if found else None
