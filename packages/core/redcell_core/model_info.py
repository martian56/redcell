"""What the console shows next to a model: prices, context window and what it reads and writes.
Values the catalog does not have stay None; nothing is guessed."""

from __future__ import annotations

from . import model_caps
from .engine.pricing import exact_price


def _price_note(caps: model_caps.ModelCaps) -> str | None:
    price = caps.price or {}
    if price.get("free"):
        return "free"
    for key, unit in (("per_million_input_tokens", "per million tokens"), ("per_minute", "per minute"), ("per_million_chars", "per million characters"),
                      ("per_second", "per second of audio"), ("per_image", "per image"),
                      ("per_million_image_tokens", "per million image tokens")):
        if isinstance(price.get(key), (int, float)):
            return f"${price[key]:g} {unit}"
    return None


def _specialist_tokens(caps: model_caps.ModelCaps) -> tuple[float, float] | None:
    tokens = (caps.price or {}).get("per_million_tokens")
    if isinstance(tokens, (list, tuple)) and len(tokens) == 2:
        return float(tokens[0]), float(tokens[1])
    return None


def describe(provider: str, label: str, model: str) -> dict:
    caps = model_caps.caps(provider, model)
    price = exact_price(model, provider) if caps.kind == "chat" else _specialist_tokens(caps)
    return {
        "provider": provider,
        "provider_label": label,
        "model": model,
        "input_price": price[0] if price else None,
        "output_price": price[1] if price else None,
        "price_note": _price_note(caps),
        "context": caps.context,
        "max_output": caps.max_output,
        "input": list(caps.input) if caps.known else None,
        "output": list(caps.output) if caps.known else None,
    }
