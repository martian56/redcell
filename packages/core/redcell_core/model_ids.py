"""The check a model id must pass. It does not have to be in the catalog."""

from __future__ import annotations

MAX_LENGTH = 200


def problem(model: str) -> str | None:
    """Why this text cannot be a model id, or None when it can."""
    if not model:
        return "Enter a model id."
    if len(model) > MAX_LENGTH:
        return f"A model id can be at most {MAX_LENGTH} characters long."
    if not model.isprintable() or any(c.isspace() for c in model):
        return "A model id cannot contain spaces or control characters."
    return None
