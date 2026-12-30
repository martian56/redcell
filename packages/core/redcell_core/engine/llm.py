"""Provider-agnostic LLM client built on LiteLLM. `complete` returns the assistant
message with any tool calls."""

from __future__ import annotations

import asyncio
import importlib
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..config import settings
from ..schemas import LlmSettings
from .pricing import estimate_cost
from .provider_errors import is_context_overflow, is_fatal_provider_error

# provider id -> LiteLLM model prefix. Providers LiteLLM does not route natively
# fall back to an OpenAI-compatible base URL from settings.
_PREFIX = {
    "openai": "",
    "anthropic": "anthropic/",
    "google": "gemini/",
    "xai": "xai/",
    "deepseek": "deepseek/",
    "moonshot": "moonshot/",
    "zhipu": "zhipu/",
    "qwen": "dashscope/",
    "mistral": "mistral/",
    "groq": "groq/",
    "together": "together_ai/",
    "fireworks": "fireworks_ai/",
    "cohere": "cohere/",
    "perplexity": "perplexity/",
    "deepinfra": "deepinfra/",
    "openrouter": "openrouter/",
    "ollama": "ollama/",
    "custom": "openai/",
}

OLLAMA_URL = "http://localhost:11434"


KEYLESS_PROVIDERS = frozenset({"ollama", "custom"})


def resolve_provider_credentials(
    provider: str,
    stored_key: str,
    stored_base: str | None,
    base: LlmSettings,
    *,
    inherit_same_provider_base: bool = False,
) -> tuple[str, str | None]:
    same_provider = provider == base.provider
    if stored_key:
        fallback_base = base.api_base if (inherit_same_provider_base and same_provider) else None
        return stored_key, stored_base or fallback_base or None
    if provider in KEYLESS_PROVIDERS and stored_base:
        if (
            same_provider
            and base.api_key
            and base.api_base
            and stored_base.rstrip("/") == base.api_base.rstrip("/")
        ):
            return base.api_key, stored_base
        return "", stored_base
    if same_provider:
        return base.api_key, base.api_base or None
    return "", stored_base or None


def has_usable_credentials(provider: str, api_key: str, api_base: str | None) -> bool:
    """Whether a resolved credential pair can safely construct an LlmClient.

    Ollama can run keyless against its explicit localhost default; `custom`
    always requires an explicit resolved endpoint so LiteLLM's OpenAI
    routing never falls back to OpenAI's default host or `OPENAI_API_KEY`.
    """
    if provider == "custom":
        return bool(api_base)
    if api_key:
        return True
    return provider == "ollama"


async def load_litellm() -> Any:
    return await asyncio.to_thread(importlib.import_module, "litellm")


FAILOVER_COOLDOWN_SECONDS = 300.0


class LlmClient:
    def __init__(self, cfg: LlmSettings, fallbacks: list[LlmClient] | None = None, *,
                 raise_overflow: bool = False) -> None:
        self.cfg = cfg
        self.fallbacks = fallbacks or []
        self.raise_overflow = raise_overflow
        self._active = 0
        self._retry_primary_at = 0.0

    def _chain(self) -> list[tuple[int, LlmClient]]:
        chain = [(0, self), *((i + 1, fb) for i, fb in enumerate(self.fallbacks))]
        if self._active and time.monotonic() >= self._retry_primary_at:
            self._active = 0
        return sorted(chain, key=lambda pair: pair[0] != self._active)

    def current_cfg(self) -> LlmSettings:
        """The model the next call goes to first."""
        return self._chain()[0][1].cfg

    def rotate_to(self, position: int) -> LlmClient:
        """A client that starts on [self, *fallbacks][position] and fails over through the rest in order, wrapping."""
        pool = [self, *self.fallbacks]
        position %= len(pool)
        if position == 0:
            return self
        order = pool[position:] + pool[:position]
        return LlmClient(order[0].cfg, fallbacks=order[1:], raise_overflow=self.raise_overflow)

    def _model(self) -> str:
        prefix = _PREFIX.get(self.cfg.provider, "")
        model = self.cfg.model
        return model if model.startswith(prefix) or not prefix else prefix + model

    def _kwargs(self) -> dict[str, Any]:
        kw: dict[str, Any] = {}
        if self.cfg.api_key:
            kw["api_key"] = self.cfg.api_key
        elif self.cfg.provider == "custom" and self.cfg.api_base:
            # OpenAI SDK rejects an omitted api_key and otherwise reads
            # OPENAI_API_KEY from the environment; pass a non-secret sentinel
            # so keyless OpenAI-compatible endpoints work without leaking env keys.
            kw["api_key"] = "not-required"
        if self.cfg.api_base:
            kw["api_base"] = self.cfg.api_base
        elif self.cfg.provider == "ollama":
            kw["api_base"] = OLLAMA_URL
        if self.cfg.reasoning_effort and self.cfg.provider in ("openai", "anthropic", "openrouter"):
            kw["reasoning_effort"] = self.cfg.reasoning_effort
        kw["num_retries"] = 0
        kw["timeout"] = settings.llm_timeout_seconds
        # Unsupported params (e.g. reasoning on a non-reasoning model) are dropped, not errored.
        kw["drop_params"] = True
        return kw

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        *,
        prepare: Callable[[LlmClient], Awaitable[list[dict[str, Any]]]] | None = None,
    ) -> dict[str, Any]:
        """Complete on the active model, failing over down the ordered fallback
        list when a call errors after its own retries. A fallback that answers stays
        active for a cooldown so a dead primary is not retried on every call. With
        `raise_overflow` a conversation that is too long is handed back to the caller
        to shorten instead of being sent to the next model. `prepare` builds the messages
        for the model that is about to be called, in place of `messages`."""
        if not self.fallbacks:
            sent = await prepare(self) if prepare else messages
            return await self._complete_once(sent, tools, tool_choice)
        first_error: Exception | None = None
        last_error: Exception | None = None
        for index, client in self._chain():
            try:
                sent = await prepare(client) if prepare else messages
                out = await client._complete_once(sent, tools, tool_choice)
            except Exception as exc:
                if self.raise_overflow and is_context_overflow(exc):
                    exc.refused_by = (client.cfg.provider, client.cfg.model)
                    raise
                first_error = first_error or exc
                last_error = exc
                continue
            if first_error is not None:
                out["failover"] = {
                    "provider": client.cfg.provider,
                    "model": client.cfg.model,
                    "error": str(first_error)[:200],
                }
            if index != self._active:
                self._active = index
                self._retry_primary_at = time.monotonic() + FAILOVER_COOLDOWN_SECONDS
            return out
        assert last_error is not None
        raise last_error

    async def _complete_once(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> dict[str, Any]:
        if not has_usable_credentials(self.cfg.provider, self.cfg.api_key, self.cfg.api_base):
            if self.cfg.provider == "custom":
                raise ValueError("Custom provider requires an explicit api_base URL")
            raise ValueError(f"No API key configured for provider {self.cfg.provider}")
        litellm = await load_litellm()

        kwargs = self._kwargs()
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice
        # Ask OpenRouter to report the actual charge in usage.cost, and to return reasoning traces.
        if self.cfg.provider == "openrouter":
            eb = kwargs.setdefault("extra_body", {})
            eb["usage"] = {"include": True}
            if self.cfg.reasoning_effort:
                eb["reasoning"] = {"effort": self.cfg.reasoning_effort}
        resp = await self._acompletion(litellm, messages, kwargs)
        choice = resp["choices"][0]["message"]
        out: dict[str, Any] = {"role": "assistant", "content": choice.get("content") or ""}
        reasoning = _reasoning(choice)
        if reasoning:
            out["reasoning"] = reasoning
        tcs = choice.get("tool_calls") or []
        if tcs:
            out["tool_calls"] = [
                {"id": tc["id"], "name": tc["function"]["name"], "arguments": tc["function"]["arguments"]}
                for tc in tcs
            ]
        total, prompt, completion = _usage(resp)
        out["usage_tokens"] = total
        out["input_tokens"] = prompt
        out["output_tokens"] = completion
        out["answered_by"] = {"provider": self.cfg.provider, "model": self.cfg.model}
        out["cost"] = self._cost(resp, prompt, completion)
        return out

    async def _acompletion(self, litellm: Any, messages: list[dict[str, Any]], kwargs: dict[str, Any]) -> Any:
        """One completion with LiteLLM's retry pattern (one call plus `llm_num_retries` more, backing off
        on rate limits), except that a refused key or account fails at once instead of being retried."""
        retries = max(0, int(settings.llm_num_retries or 0))
        backoff = False
        for attempt in range(retries + 1):
            call_kwargs = kwargs if attempt == 0 else {**kwargs, "max_retries": 0}
            try:
                return await litellm.acompletion(model=self._model(), messages=messages, **call_kwargs)
            except Exception as exc:
                if attempt == retries or is_fatal_provider_error(exc) or is_context_overflow(exc):
                    raise
                if attempt == 0:
                    backoff = isinstance(exc, getattr(litellm, "RateLimitError", ()))
            if backoff and attempt > 0:
                await asyncio.sleep(min(2 ** (attempt - 1), 10))

    def _cost(self, resp: Any, prompt_tokens: int, completion_tokens: int) -> float:
        # 1. OpenRouter reports the real charge in usage.cost when include is set.
        if self.cfg.provider == "openrouter":
            direct = _usage_cost(resp)
            if direct:
                return direct
        # 2. LiteLLM's price map, accurate for models it knows.
        try:
            import litellm

            metered = float(litellm.completion_cost(completion_response=resp) or 0.0)
            if metered:
                return metered
        except Exception:
            pass
        # 3. Our fallback table for the catalog models.
        return estimate_cost(self.cfg.model, prompt_tokens, completion_tokens, self.cfg.provider)


def refused_by(exc: Exception) -> tuple[str, str] | None:
    """The provider and model that refused a conversation for its length, when a fallback list was in use."""
    return getattr(exc, "refused_by", None)


def _reasoning(choice: Any) -> str:
    """The model's reasoning trace, when the provider returns one. LiteLLM normalizes it to
    reasoning_content; some providers use reasoning. Returns '' when absent."""
    for name in ("reasoning_content", "reasoning"):
        val = _field(choice, name)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _usage_obj(resp: Any) -> Any:
    if resp is None:
        return None
    if hasattr(resp, "get"):
        return resp.get("usage")
    return getattr(resp, "usage", None)


def _field(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    if hasattr(obj, name):
        return getattr(obj, name)
    if hasattr(obj, "get"):
        return obj.get(name)
    return None


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except Exception:
        return 0


def _usage(resp: Any) -> tuple[int, int, int]:
    u = _usage_obj(resp)
    total = _int(_field(u, "total_tokens"))
    prompt = _int(_field(u, "prompt_tokens"))
    completion = _int(_field(u, "completion_tokens"))
    if not total:
        total = prompt + completion
    elif prompt and not completion:
        completion = max(total - prompt, 0)
    return total, prompt, completion


def _usage_cost(resp: Any) -> float:
    u = _usage_obj(resp)
    try:
        return float(_field(u, "cost") or 0.0)
    except Exception:
        return 0.0
