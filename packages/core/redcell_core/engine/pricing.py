"""Fallback token pricing for models LiteLLM does not price.

Prices are USD per 1M tokens as (input, output). LiteLLM is tried first in the
client. The synced provider price file is checked next, then the table below
(and future variants via a family match). Local providers cost nothing. A custom
endpoint can serve any model, so only a listed name is priced there, never a guess.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..model_caps import nearest_listed

_DATA = Path(__file__).resolve().parents[1] / "data"


def _read(name: str) -> dict:
    try:
        raw = json.loads((_DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _pair(v) -> tuple[float, float] | None:
    try:
        if isinstance(v, dict):
            return float(v["input"]), float(v["output"])
        return float(v[0]), float(v[1])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _load_synced() -> dict[str, dict[str, tuple[float, float]]]:
    out: dict[str, dict[str, tuple[float, float]]] = {}
    for raw in (_read("provider_prices.json"), _read("openrouter_prices.json")):
        for provider, table in raw.items():
            for mid, v in (table or {}).items():
                pair = _pair(v)
                if pair is not None:
                    out.setdefault(provider, {})[mid.lower()] = pair
    return out


SYNCED = _load_synced()

PRICES: dict[str, tuple[float, float]] = {
    "gpt-5.6": (5.0, 30.0),
    "gpt-5.5": (5.0, 30.0),
    "gpt-5.4": (2.5, 15.0),
    "gpt-5.4-mini": (0.75, 4.5),
    "o4-mini": (1.1, 4.4),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-4-5": (0.8, 4.0),
    "gemini-3.1-pro": (2.5, 10.0),
    "gemini-3.6-flash": (1.5, 7.5),
    "gemini-3.1-flash-lite": (0.25, 1.5),
    "deepseek-v4-pro": (0.66, 1.98),
    "deepseek-v4-flash": (0.09, 0.18),
    "deepseek-v4.1-flash": (0.14, 0.42),
    "deepseek-r2": (0.7, 2.4),
    "kimi-k3": (3.0, 15.0),
    "kimi-k2.7-code": (0.63, 3.5),
    "glm-5.3": (1.19516, 4.18306),
    "glm-5.2": (1.19516, 4.18306),
    "glm-4.6": (0.4, 1.6),
    "glm-4.5-air": (0.2, 1.1),
    "llama-4-70b": (0.6, 0.9),
    "qwen3-72b": (0.6, 0.9),
    "deepseek-v4": (0.6, 1.7),
}

_FREE_PROVIDERS = {"ollama"}
_NO_GUESS_PROVIDERS = {"custom"}


def _norm(model: str) -> str:
    return model.split("/")[-1].strip().lower()


def price_for(model: str, provider: str | None = None) -> tuple[float, float] | None:
    table = SYNCED.get(provider or "", {})
    low = model.strip().lower()
    listed = nearest_listed(table, low)
    if listed is not None:
        return listed
    n = _norm(model)
    if provider in _NO_GUESS_PROVIDERS:
        return nearest_listed(PRICES, n)
    if n in PRICES:
        return PRICES[n]
    prefix = max((key for key in PRICES if n.startswith(key)), key=len, default=None)
    if prefix is not None:
        return PRICES[prefix]
    for key, val in PRICES.items():
        if key.startswith(n):
            return val
    fam = n.split("-")[0]
    for key, val in PRICES.items():
        if key.split("-")[0] == fam:
            return val
    return None


def exact_price(model: str, provider: str | None = None) -> tuple[float, float] | None:
    """The synced price for exactly this model, or the table entry with exactly its name. No
    family guess, so a model nobody priced stays unknown."""
    found = SYNCED.get(provider or "", {}).get(model.strip().lower())
    if found is not None:
        return found
    return PRICES.get(_norm(model))


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int, provider: str | None = None) -> float:
    if provider in _FREE_PROVIDERS:
        return 0.0
    p = price_for(model, provider)
    if p is None:
        return 0.0
    inp, outp = p
    return round(prompt_tokens / 1_000_000 * inp + completion_tokens / 1_000_000 * outp, 6)
