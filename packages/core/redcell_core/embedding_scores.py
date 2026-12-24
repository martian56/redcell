"""A vector with the model that made it, and how close two texts must score for that model.

Models spread their scores differently, so the limits belong to the model. The ones for the local
model were measured on tests/golden/embedding_pairs.json. The rest are careful defaults: a missed
duplicate only costs an extra entry, while a wrong one loses a lesson.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from . import embed_model

LOCAL = "local"
LOCAL_LABEL = f"{LOCAL}/{embed_model.NAME}"


class Embedding(NamedTuple):
    values: list[float]
    model: str


class Limits(NamedTuple):
    duplicate: float
    relevant: float


LOCAL_LIMITS = Limits(duplicate=0.86, relevant=0.27)
DEFAULT_LIMITS = Limits(duplicate=0.95, relevant=0.5)

_KNOWN = (
    (re.compile(r"text-embedding-3-small"), Limits(duplicate=0.85, relevant=0.3)),
    (re.compile(r"text-embedding-3-large"), Limits(duplicate=0.9, relevant=0.3)),
    (re.compile(r"minilm|mpnet"), Limits(duplicate=0.9, relevant=0.3)),
    (re.compile(r"ada-002|(^|/)(e5|gte|multilingual-e5)-"), Limits(duplicate=0.97, relevant=0.8)),
    (re.compile(r"/bge-"), Limits(duplicate=0.95, relevant=0.62)),
)


def limits(model: str) -> Limits:
    if model == LOCAL_LABEL:
        return LOCAL_LIMITS
    name = model.lower()
    return next((found for pattern, found in _KNOWN if pattern.search(name)), DEFAULT_LIMITS)


def label(provider: str, model: str) -> str:
    """The name stored with a vector. OpenRouter ids already start with the vendor, so the same OpenAI
    model gets the same name whether it is called directly or through OpenRouter."""
    return model if provider == "openrouter" else f"{provider}/{model}"
