"""What the console shows next to a model: prices, context window and what it reads and writes.
Values the catalog does not have stay None; nothing is guessed."""

from __future__ import annotations

from . import model_caps
from .engine.pricing import exact_price


def _price_note(caps: model_caps.ModelCaps) -> str | None:
    price = caps.price or {}
    if isinstance(price.get("per_minute"), (int, float)):
        return f"${price['per_minute']:g} per minute"
    if isinstance(price.get("per_million_chars"), (int, float)):
        return f"${price['per_million_chars']:g} per million characters"
    if isinstance(price.get("per_image"), (int, float)):
        return f"${price['per_image']:g} per image"
    return None


def describe(provider: str, label: str, model: str) -> dict:
    caps = model_caps.caps(provider, model)
    price = None if caps.kind != "chat" else exact_price(model, provider)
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
