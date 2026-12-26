"""What each catalog model can take in and give back.

Chat models get their modalities from the synced catalog (OpenRouter and models.dev, written to
data/model_capabilities.json), then from the family rules in data/model_families.json, then text
only. Models that are not chat models (speech to text, text to speech, image generation, embeddings)
are not in the provider model lists at all: they live in SPECIALISTS below, so they never reach the
chat model picker, and only the helper resolver and the embedding choice see them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

INPUTS = ("text", "image", "file", "audio", "video")
OUTPUTS = ("text", "image", "audio")
TASK_TAGS = ("speech_to_text", "text_to_speech", "image_generation", "embeddings")

_DATA = Path(__file__).parent / "data"
CAPABILITIES_FILE = _DATA / "model_capabilities.json"
SPECIALISTS_FILE = _DATA / "specialists.json"
FAMILIES_FILE = _DATA / "model_families.json"

UNKNOWN = {"input": ["text"], "output": ["text"], "unknown": True}

_ALIASES = {
    "text": "text", "image": "image", "images": "image", "file": "file", "files": "file", "pdf": "file",
    "document": "file", "audio": "audio", "speech": "audio", "video": "video",
}


@dataclass(frozen=True)
class ModelCaps:
    provider: str
    model: str
    kind: str = "chat"
    input: tuple[str, ...] = ("text",)
    output: tuple[str, ...] = ("text",)
    tasks: tuple[str, ...] = ()
    price: dict = field(default_factory=dict, hash=False, compare=False)
    source: str = "default"
    context: int | None = None
    max_output: int | None = None
    voices: tuple[str, ...] = field(default=(), compare=False)
    formats: tuple[str, ...] = field(default=(), compare=False)
    dimension: int | None = None

    @property
    def known(self) -> bool:
        return self.source not in ("unknown", "default")

    def takes(self, modality: str) -> bool:
        return modality in self.input

    def gives(self, modality: str) -> bool:
        return modality in self.output

    def as_json(self) -> dict:
        out: dict = {"input": list(self.input), "output": list(self.output)}
        if self.tasks:
            out["tasks"] = list(self.tasks)
        return out


def normalise(values, allowed: tuple[str, ...]) -> list[str]:
    seen = {_ALIASES.get(str(v).strip().lower()) for v in (values or [])}
    return [m for m in allowed if m in seen]


def _count(value) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def limits(context, max_output) -> dict:
    out: dict = {}
    if _count(context):
        out["context"] = _count(context)
    if _count(max_output):
        out["max_output"] = _count(max_output)
    return out


def limits_from_openrouter(model: dict) -> dict:
    return limits(model.get("context_length"), (model.get("top_provider") or {}).get("max_completion_tokens"))


def limits_from_models_dev(model: dict) -> dict:
    lim = model.get("limit") or {}
    return limits(lim.get("context"), lim.get("output"))


def with_limits(entry: dict, found: dict) -> dict:
    base = {k: v for k, v in entry.items() if k not in ("context", "max_output")} if found else dict(entry)
    return {**base, **found}


def from_openrouter(model: dict) -> dict | None:
    arch = model.get("architecture") or {}
    raw_in = arch.get("input_modalities")
    raw_out = arch.get("output_modalities")
    if not raw_in and not raw_out:
        return None
    inp = normalise(raw_in or ["text"], INPUTS) or ["text"]
    out = normalise(raw_out or ["text"], OUTPUTS) or ["text"]
    tags = ["embeddings"] if "embeddings" in [str(x).lower() for x in raw_out or []] else []
    entry: dict = {"input": inp, "output": out}
    if tags:
        entry["tasks"] = tags
    return entry


def from_models_dev(model: dict) -> dict | None:
    mods = model.get("modalities") or {}
    raw_in, raw_out = mods.get("input"), mods.get("output")
    if not raw_in and not raw_out:
        return None
    inp = normalise(raw_in or ["text"], INPUTS) or ["text"]
    if model.get("attachment") and "file" not in inp and "image" in inp:
        inp = normalise([*inp, "file"], INPUTS)
    out = normalise(raw_out or ["text"], OUTPUTS) or ["text"]
    return {"input": inp, "output": out}


def _bare(model: str) -> str:
    return model.lower().rsplit("/", 1)[-1].split(":", 1)[0]


@lru_cache(maxsize=1)
def _families() -> tuple[tuple[re.Pattern, dict], ...]:
    try:
        raw = json.loads(FAMILIES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    rules = []
    for rule in raw.get("families") or []:
        try:
            rules.append((re.compile(rule["match"]), {"input": normalise(rule.get("input"), INPUTS) or ["text"],
                                                     "output": normalise(rule.get("output"), OUTPUTS) or ["text"]}))
        except (KeyError, re.error):
            continue
    return tuple(rules)


def family(model: str) -> dict | None:
    bare = _bare(model)
    for pattern, entry in _families():
        if pattern.search(bare):
            return {"input": list(entry["input"]), "output": list(entry["output"])}
    return None


@lru_cache(maxsize=1)
def _synced() -> dict[str, dict[str, dict]]:
    try:
        raw = json.loads(CAPABILITIES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {p: {m.lower(): v for m, v in (t or {}).items() if isinstance(v, dict)}
            for p, t in raw.items() if isinstance(t, dict)}


_generation = 0


def generation() -> int:
    return _generation


def reload() -> None:
    global _generation
    _generation += 1
    _synced.cache_clear()
    _families.cache_clear()
    _synced_specialists.cache_clear()
    _provider_specialists.cache_clear()
    _provider_lookup.cache_clear()
    _caps.cache_clear()


def _spec(model: str, kind: str, inp: list[str], out: list[str], tasks: list[str], **price) -> dict:
    return {"model": model, "kind": kind, "input": inp, "output": out, "tasks": tasks, "price": price}


def _stt(model: str, per_minute: float) -> dict:
    return _spec(model, "transcription", ["audio"], ["text"], ["speech_to_text"], per_minute=per_minute)


def _tts(model: str, per_million_chars: float, voice: str) -> dict:
    entry = _spec(model, "speech", ["text"], ["audio"], ["text_to_speech"], per_million_chars=per_million_chars)
    entry["voices"] = [voice]
    return entry


def _img(model: str, per_image: float) -> dict:
    return _spec(model, "image", ["text"], ["image"], ["image_generation"], per_image=per_image)


def _embed(model: str, price: float | None, dimension: int, context: int) -> dict:
    entry = _spec(model, "embedding", ["text"], [], ["embeddings"])
    entry["price"] = {"free": True} if price is None else {"per_million_input_tokens": price}
    return {**entry, "dimension": dimension, "context": context}


EMBEDDING_DIMENSIONS = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    "gemini-embedding-001": 3072,
    "gemini-embedding-2": 3072,
    "gemini-embedding-2-preview": 3072,
    "embed-v4": 1536,
    "mistral-embed": 1024,
    "qwen3-embedding-4b": 2560,
    "qwen3-embedding-8b": 4096,
}
_DIMENSION = re.compile(r"\b(\d[\d,]{1,6})[- ]dimension", re.I)


def embedding_dimension(model: str, description: str | None = None) -> int | None:
    """The length of the vectors a model returns by default, when it is known or its description says it."""
    known = EMBEDDING_DIMENSIONS.get(_bare(model))
    if known:
        return known
    found = _DIMENSION.search(description or "")
    return _count(found[1].replace(",", "")) if found else None


SPECIALISTS: dict[str, list[dict]] = {
    "openai": [
        _stt("gpt-4o-mini-transcribe", 0.003),
        _stt("gpt-4o-transcribe", 0.006),
        _stt("whisper-1", 0.006),
        _tts("gpt-4o-mini-tts", 12.0, "alloy"),
        _tts("tts-1", 15.0, "alloy"),
        _img("gpt-image-1", 0.042),
    ],
    "groq": [
        _stt("whisper-large-v3-turbo", 0.000667),
        _stt("whisper-large-v3", 0.00185),
        _tts("canopylabs/orpheus-v1-english", 22.0, "troy"),
    ],
    "mistral": [
        _stt("voxtral-mini-latest", 0.003),
        _tts("voxtral-mini-tts-latest", 13.0, "en_paul_neutral"),
    ],
    "together": [
        _stt("openai/whisper-large-v3", 0.0015),
    ],
    "google": [
        _tts("gemini-3.8-flash-lite-tts", 30.0, "Kore"),
        _img("gemini-3.1-flash-image", 0.045),
    ],
    "qwen": [
        _tts("qwen3-tts-flash", 10.0, "Cherry"),
    ],
    "xai": [
        _img("grok-imagine-image", 0.02),
    ],
    "ollama": [
        _embed("nomic-embed-text", None, 768, 8192),
        _embed("mxbai-embed-large", None, 1024, 512),
    ],
}


_SHAPES = {
    "speech": (["text"], ["audio"], ["text_to_speech"]),
    "transcription": (["audio"], ["text"], ["speech_to_text"]),
    "image": (["text"], ["image"], ["image_generation"]),
    "embedding": (["text"], [], ["embeddings"]),
}
_DEFAULT_VOICE = {"openai": "alloy", "google": "Kore", "qwen": "Cherry", "mistral": "en_paul_neutral",
                  "groq": "troy", "custom": "alloy"}


def default_voice(provider: str) -> str | None:
    return _DEFAULT_VOICE.get(provider)


@lru_cache(maxsize=1)
def _synced_specialists() -> dict[str, dict[str, dict]]:
    try:
        raw = json.loads(SPECIALISTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {p: t for p, t in raw.items() if isinstance(t, dict)}


@lru_cache(maxsize=1)
def _litellm_names() -> frozenset[str] | None:
    try:
        import litellm
    except ImportError:
        return None
    return frozenset(litellm.model_cost)


def callable_direct(provider: str, model: str) -> bool:
    """A direct provider's speech, transcription, image or embedding model is only offered when LiteLLM knows
    how to call it. OpenRouter models are called over OpenRouter's own HTTP API."""
    if provider == "openrouter":
        return True
    names = _litellm_names()
    if names is None:
        return True
    from .engine.llm import _PREFIX
    prefix = _PREFIX.get(provider, "")
    return f"{prefix}{model}" in names or model in names


def _entry_caps(pid: str, e: dict, source: str) -> ModelCaps:
    inp, out, tags = _SHAPES[e["kind"]]
    voices = tuple(e.get("voices") or ())
    if e["kind"] == "speech" and not voices and pid in _DEFAULT_VOICE:
        voices = (_DEFAULT_VOICE[pid],)
    return ModelCaps(provider=pid, model=e["model"], kind=e["kind"],
                     input=tuple(e.get("input") or inp), output=tuple(e.get("output") or out),
                     tasks=tuple(e.get("tasks") or tags), price=dict(e.get("price") or {}), source=source,
                     voices=voices, formats=tuple(e.get("formats") or ()), context=_count(e.get("context")),
                     dimension=_count(e.get("dimension")))


def _specialist_providers() -> list[str]:
    return sorted(set(SPECIALISTS) | set(_synced_specialists()))


@lru_cache(maxsize=64)
def _provider_specialists(pid: str) -> tuple[ModelCaps, ...]:
    hand = {e["model"]: e for e in SPECIALISTS.get(pid, [])}
    found: list[ModelCaps] = []
    for mid, e in sorted((_synced_specialists().get(pid) or {}).items()):
        if mid in hand or e.get("kind") not in _SHAPES:
            continue
        if callable_direct(pid, mid):
            found.append(_entry_caps(pid, {**e, "model": mid}, "catalog"))
    found += [_entry_caps(pid, e, "override") for e in hand.values()]
    return tuple(found)


@lru_cache(maxsize=64)
def _provider_lookup(pid: str) -> dict[str, ModelCaps]:
    out: dict[str, ModelCaps] = {}
    for c in _provider_specialists(pid):
        out.setdefault(c.model, c)
    return out


def specialists(provider: str | None = None) -> list[ModelCaps]:
    if provider is not None:
        return list(_provider_specialists(provider)) if provider in _specialist_providers() else []
    return [c for pid in _specialist_providers() for c in _provider_specialists(pid)]


def specialist(provider: str, model: str) -> ModelCaps | None:
    if provider not in _specialist_providers():
        return None
    return _provider_lookup(provider).get(model)


_DATE = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{6}|\d{4}|\d{2}-\d{2})$")


def undated(model: str) -> str:
    """The id without a date at its end, keeping a variant such as ":tee"."""
    base, sep, variant = model.partition(":")
    return _DATE.sub("", base) + sep + variant


def nearest_listed(table: dict, model: str):
    """The entry for this id, else for the same id without its date, else for the plain undated model."""
    low = model.lower()
    for key in (low, undated(low), undated(low).partition(":")[0]):
        if key in table:
            return table[key]
    return None


def caps(provider: str, model: str) -> ModelCaps:
    return _caps(provider, model)


@lru_cache(maxsize=8192)
def _caps(provider: str, model: str) -> ModelCaps:
    special = specialist(provider, model)
    if special is not None:
        return special
    table = _synced().get(provider) or {}
    entry = nearest_listed(table, model)
    source = "catalog"
    if entry is None:
        entry = family(model)
        source = "family"
    if entry is None:
        return ModelCaps(provider=provider, model=model, source="unknown")
    if entry.get("unknown"):
        source = "unknown"
    inp = tuple(normalise(entry.get("input"), INPUTS) or ["text"])
    out = tuple(normalise(entry.get("output"), OUTPUTS) or ["text"])
    tags = tuple(t for t in entry.get("tasks") or [] if t in TASK_TAGS)
    return ModelCaps(provider=provider, model=model, input=inp, output=out, tasks=tags, source=source,
                     context=_count(entry.get("context")), max_output=_count(entry.get("max_output")))


def dump(tables: dict[str, dict]) -> str:
    """The capability file text: one line per model so sync diffs stay readable."""
    lines = ["{"]
    providers = sorted(tables)
    for i, provider in enumerate(providers):
        lines.append(f"  {json.dumps(provider)}: {{")
        models = sorted(tables[provider].items())
        for j, (mid, entry) in enumerate(models):
            sep = "," if j < len(models) - 1 else ""
            lines.append(f"    {json.dumps(mid, ensure_ascii=False)}: {json.dumps(entry, ensure_ascii=False)}{sep}")
        lines.append("  }" + ("," if i < len(providers) - 1 else ""))
    lines.append("}")
    return "\n".join(lines) + "\n"


def backfill(catalog: dict[str, list[str]], existing: dict[str, dict]) -> dict[str, dict]:
    """Capabilities for every catalog model with no network: an entry already synced is kept,
    otherwise the family rules fill it, otherwise the model is text only."""
    out: dict[str, dict] = {}
    for provider, ids in catalog.items():
        known = {k.lower(): v for k, v in (existing.get(provider) or {}).items()}
        table: dict[str, dict] = {}
        for mid in ids:
            entry = known.get(mid.lower())
            if entry is None or (entry.get("unknown") and family(mid)):
                entry = family(mid) or dict(UNKNOWN)
            table[mid] = entry
        out[provider] = dict(sorted(table.items()))
    return out
