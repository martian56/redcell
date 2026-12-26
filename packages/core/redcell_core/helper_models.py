"""Helper models: the main model is in charge, and a helper reads or produces what it cannot.

`resolve_helper` picks the model for one task in this order: the operator's choice in Settings,
then the main model itself when it handles the modality natively (no helper call at all), then the
best catalog model with that capability among providers that have a key. Same provider as the main
model first, then the cheapest by the catalog's prices, then by name, so the choice is stable.
"""

from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass, field
from functools import lru_cache

from . import model_caps, model_info
from .engine.pricing import exact_price

TASKS = ("see_image", "read_file", "hear_audio", "watch_video", "speak", "draw")

LABELS = {
    "see_image": "Images",
    "read_file": "Documents and PDFs",
    "hear_audio": "Voice and audio",
    "watch_video": "Video",
    "speak": "Read aloud",
    "draw": "Image generation",
}

NOUNS = {
    "see_image": "read images",
    "read_file": "read PDFs and documents",
    "hear_audio": "transcribe audio",
    "watch_video": "watch video",
    "speak": "read text aloud",
    "draw": "draw images",
}

_INPUT = {"see_image": "image", "read_file": "file", "hear_audio": "audio", "watch_video": "video"}
_SPECIALIST_TAG = {"hear_audio": "speech_to_text", "speak": "text_to_speech", "draw": "image_generation"}
_TRANSCRIBES = ("whisper", "transcri")
KEYLESS = frozenset({"ollama", "custom"})
ROUTERS = ("openrouter/",)


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    label: str
    models: tuple[str, ...] = ()
    needs_key: bool = True


@dataclass(frozen=True)
class Resolution:
    task: str
    provider: str | None = None
    model: str | None = None
    kind: str = "chat"
    native: bool = False
    source: str = "none"
    reason: str = ""
    enable_with: tuple[str, ...] = field(default=())
    main_unknown: bool = False

    @property
    def available(self) -> bool:
        return self.provider is not None and self.model is not None

    @property
    def label(self) -> str:
        return f"{self.provider}/{self.model}" if self.available else ""


def can_do(caps: model_caps.ModelCaps, task: str) -> bool:
    tag = _SPECIALIST_TAG.get(task)
    if caps.kind != "chat":
        return bool(tag) and tag in caps.tasks
    modality = _INPUT.get(task)
    return bool(modality) and caps.takes(modality)


def _chosen_kind(caps: model_caps.ModelCaps, task: str) -> str:
    """How to call the operator's own choice. An unlisted transcription model is told apart by its name."""
    if task == "hear_audio" and caps.source != "catalog" and any(m in caps.model.lower() for m in _TRANSCRIBES):
        return "transcription"
    return caps.kind


def _specialist_estimate(caps: model_caps.ModelCaps) -> float:
    """Rough cost of one typical job: a minute of audio to transcribe, about a thousand characters
    (a minute of speech) to read aloud, or one image to draw."""
    price = caps.price or {}
    if price.get("free"):
        return 0.0
    tokens = price.get("per_million_tokens")
    if isinstance(tokens, (list, tuple)) and len(tokens) == 2:
        if caps.kind == "transcription":
            return (tokens[0] * 1500 + tokens[1] * 200) / 1_000_000
        return (tokens[0] * 250 + tokens[1] * 1500) / 1_000_000
    for key, scale in (("per_minute", 1.0), ("per_million_chars", 0.001), ("per_second", 60.0),
                       ("per_image", 1.0), ("per_million_image_tokens", 0.001)):
        if isinstance(price.get(key), (int, float)):
            return float(price[key]) * scale
    return math.inf


def _estimate(caps: model_caps.ModelCaps) -> float:
    if caps.kind != "chat":
        return _specialist_estimate(caps)
    found = exact_price(caps.model, caps.provider)
    if found is None:
        return math.inf
    inp, out = found
    return inp * 1500 / 1_000_000 + out * 500 / 1_000_000


def candidates(task: str, providers: list[ProviderInfo]) -> list[model_caps.ModelCaps]:
    out: list[model_caps.ModelCaps] = []
    for p in providers:
        seen: set[str] = set()
        for spec in model_caps.specialists(p.id):
            if can_do(spec, task) and not _excluded(spec.model):
                out.append(spec)
                seen.add(spec.model)
        for mid in p.models:
            if mid in seen or mid.startswith(ROUTERS):
                continue
            caps = model_caps.caps(p.id, mid)
            if can_do(caps, task):
                out.append(caps)
    return out


_SKIP = (":free", ":batch")
_MUSIC = ("lyria",)


def _excluded(model: str) -> bool:
    low = model.lower()
    return low.endswith(_SKIP) or any(m in low for m in _MUSIC)


def usable(providers: list[ProviderInfo], keyed: set[str]) -> list[ProviderInfo]:
    return [p for p in providers if p.id in keyed]


def rank(task: str, options: list[model_caps.ModelCaps], main_provider: str) -> list[model_caps.ModelCaps]:
    return sorted(options, key=lambda c: (c.provider != main_provider, _estimate(c), c.provider, c.model))


def _enable_with(task: str, providers: list[ProviderInfo], keyed: set[str]) -> tuple[str, ...]:
    names = [p.label for p in providers
             if p.id not in keyed and p.needs_key and p.id not in KEYLESS and candidates(task, [p])]
    return tuple(names[:4])


def resolve_helper(task: str, *, main: tuple[str, str], providers: list[ProviderInfo], keyed: set[str],
                   choice: dict | None = None, default: tuple[str, str] | None = None) -> Resolution:
    main_provider, main_model = main
    note = ""
    main_caps = model_caps.caps(main_provider, main_model)
    unknown = bool(_INPUT.get(task)) and not main_caps.known
    if choice and choice.get("main"):
        return Resolution(task, main_provider, main_model, kind="chat", native=True, source="explicit",
                          reason=f"Sent to {main_model} itself, as chosen in Settings.", main_unknown=unknown)
    if choice and choice.get("provider") and choice.get("model"):
        cp, cm = str(choice["provider"]), str(choice["model"])
        caps = model_caps.caps(cp, cm)
        if cp in keyed or cp in KEYLESS:
            return Resolution(task, cp, cm, kind=_chosen_kind(caps, task), native=(cp, cm) == (main_provider, main_model),
                              source="explicit", reason=f"Chosen in Settings: {cm}.", main_unknown=unknown)
        note = f"The model chosen in Settings, {cm}, has no API key, so REDCELL picks one. "
    if unknown:
        note += (f"REDCELL does not know what {main_model} can read. Pick Main model if it can "
                 f"{NOUNS[task]} itself. ")
    if _INPUT.get(task) and can_do(main_caps, task):
        return Resolution(task, main_provider, main_model, kind="chat", native=True, source="native",
                          reason=f"{note}{main_model} handles this itself.")
    if default and tuple(default) != tuple(main) and default[0] in keyed:
        default_caps = model_caps.caps(*default)
        if can_do(default_caps, task):
            return Resolution(task, default[0], default[1], kind=default_caps.kind, source="automatic",
                              reason=f"{note}Automatic: {default[1]}, your default model.", main_unknown=unknown)
    ranked = rank(task, candidates(task, usable(providers, keyed)), main_provider)
    if ranked:
        best = ranked[0]
        where = next((p.label for p in providers if p.id == best.provider), best.provider)
        return Resolution(task, best.provider, best.model, kind=best.kind, source="automatic",
                          reason=f"{note}Automatic: {best.model}, the cheapest capable model on {where}.",
                          main_unknown=unknown)
    enable = _enable_with(task, providers, keyed)
    hint = f" A key for {_join(enable)} would enable it." if enable else ""
    return Resolution(task, source="none", enable_with=enable, main_unknown=unknown,
                      reason=f"{note}No model you have a key for can {NOUNS[task]}.{hint}")


def _join(names: tuple[str, ...]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " or " + names[-1]


async def context(s) -> tuple[list[ProviderInfo], set[str], dict, tuple[str, str]]:
    """Providers, keyed provider ids, the operator's helper choices and the default main model."""
    from .repositories import provider_credentials as creds_repo
    from .repositories import providers as providers_repo
    from .repositories import settings as settings_repo
    rows = await providers_repo.list_all(s)
    providers = [ProviderInfo(p.id, p.label, tuple(p.models or []), bool(p.needs_key)) for p in rows]
    keyed = set(await creds_repo.keyed_ids(s))
    llm = (await settings_repo.get(s)).llm or {}
    if llm.get("api_key") and llm.get("provider"):
        keyed.add(llm["provider"])
    choices = dict(llm.get("helpers") or {})
    return providers, keyed, choices, (str(llm.get("provider") or "moonshot"), str(llm.get("model") or "kimi-k3"))


async def resolve(s, task: str, main: tuple[str, str] | None = None) -> Resolution:
    providers, keyed, choices, default = await context(s)
    return await asyncio.to_thread(resolve_helper, task, main=main or default, providers=providers, keyed=keyed,
                                   choice=choices.get(task), default=default)


def _resolve_tasks(providers: list[ProviderInfo], keyed: set[str], choices: dict, default: tuple[str, str],
                   main: tuple[str, str]) -> dict[str, Resolution]:
    return {t: resolve_helper(t, main=main, providers=providers, keyed=keyed, choice=choices.get(t), default=default)
            for t in TASKS}


async def resolve_all(s, main: tuple[str, str] | None = None) -> tuple[dict[str, Resolution], list[ProviderInfo],
                                                                       set[str], dict]:
    providers, keyed, choices, default = await context(s)
    out = await asyncio.to_thread(_resolve_tasks, providers, keyed, choices, default, main or default)
    return out, providers, keyed, choices


def _configured(choice: dict | None) -> dict | None:
    if choice and (choice.get("main") or (choice.get("provider") and choice.get("model"))):
        return dict(choice)
    return None


def statuses(providers: list[ProviderInfo], keyed: set[str], choices: dict, default: tuple[str, str],
             main: tuple[str, str]) -> list[dict]:
    """What the helper settings show for each task: the operator's choice, the model that would do
    it now, why, and every capable model the operator could pick. Cached on all of its inputs and
    the catalog generation, so a changed key, choice or main model is never served stale."""
    frozen = json.dumps(choices or {}, sort_keys=True, default=str)
    return list(_statuses(tuple(providers), frozenset(keyed), frozen, tuple(default), tuple(main),
                          model_caps.generation()))


@lru_cache(maxsize=128)
def _statuses(providers: tuple[ProviderInfo, ...], keyed: frozenset[str], frozen: str, default: tuple[str, str],
              main: tuple[str, str], _generation: int) -> tuple[dict, ...]:
    choices = json.loads(frozen)
    plist, kset = list(providers), set(keyed)
    resolved = _resolve_tasks(plist, kset, choices, default, main)
    labels = {p.id: p.label for p in plist}
    able = usable(plist, kset)
    out: list[dict] = []
    for task in TASKS:
        r = resolved[task]
        options = rank(task, candidates(task, able), main[0])
        out.append({
            "task": task, "label": LABELS[task],
            "configured": _configured(choices.get(task) or None),
            "effective": {"provider": r.provider, "model": r.model} if r.available else None,
            "native": r.native, "available": r.available, "main_unknown": r.main_unknown, "reason": r.reason,
            "enable_with": list(r.enable_with),
            "options": [model_info.describe(c.provider, labels.get(c.provider, c.provider), c.model)
                        for c in options],
        })
    return tuple(out)
