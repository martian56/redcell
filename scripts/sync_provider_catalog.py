"""Refresh the model lists of the direct providers from the public models.dev database.

OpenRouter has its own sync script. This one covers the providers REDCELL talks
to directly (OpenAI, Anthropic, Google and so on), whose model ids differ from
the OpenRouter ones. Standard library only, so CI runs it with a bare `python`.
Exits 0 whether or not the catalog changed; a non-zero exit means the fetch or
parse failed. A provider whose refreshed list comes back empty keeps its old one.
Every chat model released in the last two years stays listed until models.dev marks it
deprecated or removes it. There is no limit on how many models a provider can have.
Prices (USD per 1M input and output tokens) are written next to the model lists.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

_CORE = Path(__file__).resolve().parents[1] / "packages" / "core" / "redcell_core"
_DATA = _CORE / "data"
CATALOG = _DATA / "provider_models.json"
PRICES = _DATA / "provider_prices.json"
CAPABILITIES = _DATA / "model_capabilities.json"
SPECIALISTS = _DATA / "specialists.json"

_spec = importlib.util.spec_from_file_location("model_caps", _CORE / "model_caps.py")
assert _spec and _spec.loader
model_caps = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("model_caps", model_caps)
_spec.loader.exec_module(model_caps)

SOURCES = {
    "openai": "openai",
    "anthropic": "anthropic",
    "google": "google",
    "xai": "xai",
    "deepseek": "deepseek",
    "moonshot": "moonshotai",
    "zhipu": "zhipuai",
    "qwen": "alibaba",
    "mistral": "mistral",
    "groq": "groq",
    "together": "togetherai",
    "fireworks": "fireworks-ai",
    "cohere": "cohere",
    "perplexity": "perplexity",
    "deepinfra": "deepinfra",
}

NO_TOOL_FILTER = {"perplexity"}

RECENT_DAYS = 730
MIN_MODELS = 4

EXCLUDE_MARKERS = (
    "-image", "-audio", "-tts", "-live", "-realtime", "-transcribe", "embed", "rerank", "moderation",
    "deep-research", "customtools", "-healthcare", "-legal", "-omni", "-vl", "-vision", "guard",
    "/routers/", "-spot", "-flex",
)

DATE_SNAPSHOT = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{6}|\d{4}|\d{2}-\d{4})$")


def fetch() -> dict:
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", "redcell-catalog-sync")]
    with opener.open("https://models.dev/api.json", timeout=60) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if not isinstance(payload, dict) or not payload:
        raise ValueError("models.dev returned no provider data")
    return payload


def usable(provider: str, model: dict) -> bool:
    mid = model.get("id")
    if not isinstance(mid, str) or not mid:
        return False
    low = mid.lower()
    if any(marker in low for marker in EXCLUDE_MARKERS):
        return False
    if model.get("status") == "deprecated":
        return False
    if "text" not in ((model.get("modalities") or {}).get("output") or []):
        return False
    return provider in NO_TOOL_FILTER or bool(model.get("tool_call"))


def select(provider: str, models: dict, today: dt.date) -> list[str]:
    cutoff = (today - dt.timedelta(days=RECENT_DAYS)).isoformat()
    ranked = sorted(
        (m for m in models.values() if isinstance(m, dict) and usable(provider, m)),
        key=lambda m: (str(m.get("release_date") or ""), m["id"]),
        reverse=True,
    )
    recent = [m for m in ranked if str(m.get("release_date") or "") >= cutoff]
    picked = recent if len(recent) >= MIN_MODELS else ranked[:MIN_MODELS]
    known = {m["id"] for m in picked}
    ids: list[str] = []
    seen: set[str] = set()
    for m in picked:
        mid = m["id"]
        if DATE_SNAPSHOT.search(mid) and DATE_SNAPSHOT.sub("", mid) in known:
            continue
        if mid.endswith("-fast") and DATE_SNAPSHOT.sub("", mid[:-5]) in known:
            continue
        norm = mid.lower().replace(".", "-")
        if norm in seen:
            continue
        seen.add(norm)
        ids.append(mid)
    return ids


def kept_reason(provider: str, payload: dict) -> str:
    entry = payload.get(SOURCES[provider])
    if not isinstance(entry, dict):
        return "provider missing from response"
    models = entry.get("models")
    if not isinstance(models, dict) or not models:
        return "no models in response"
    entries = [m for m in models.values() if isinstance(m, dict)]
    if entries and all(m.get("status") == "deprecated" for m in entries):
        return "all models deprecated"
    return "no usable models"


def build_with_reasons(payload: dict, old: dict, today: dt.date) -> tuple[dict[str, list[str]], dict[str, str]]:
    out: dict[str, list[str]] = {}
    kept: dict[str, str] = {}
    for provider, source in SOURCES.items():
        raw = payload.get(source)
        models = raw.get("models") if isinstance(raw, dict) else None
        picked = select(provider, models, today) if isinstance(models, dict) else []
        if picked:
            out[provider] = picked
        else:
            previous = list(old.get(provider) or [])
            out[provider] = previous
            if previous:
                kept[provider] = kept_reason(provider, payload)
    return out, kept


def build(payload: dict, old: dict, today: dt.date) -> dict:
    return build_with_reasons(payload, old, today)[0]


def prices(payload: dict, catalog: dict, old: dict) -> dict:
    out: dict[str, dict[str, list[float]]] = {}
    for provider, ids in catalog.items():
        models = (payload.get(SOURCES[provider]) or {}).get("models") or {}
        table: dict[str, list[float]] = {}
        for mid in ids:
            cost = (models.get(mid) or {}).get("cost") or {}
            inp, outp = cost.get("input"), cost.get("output")
            if isinstance(inp, (int, float)) and isinstance(outp, (int, float)):
                table[mid] = [float(inp), float(outp)]
            elif mid in (old.get(provider) or {}):
                table[mid] = old[provider][mid]
        out[provider] = table
    return out


def capabilities(payload: dict, catalog: dict, old: dict) -> dict:
    """Normalised modalities per provider model: from models.dev, else the entry already on file,
    else the family rules."""
    out: dict[str, dict[str, dict]] = {}
    for provider, ids in catalog.items():
        models = (payload.get(SOURCES[provider]) or {}).get("models") or {}
        before = old.get(provider) or {}
        table: dict[str, dict] = {}
        for mid in ids:
            source = models.get(mid) or {}
            entry = model_caps.from_models_dev(source)
            entry = entry or before.get(mid) or model_caps.family(mid) or dict(model_caps.UNKNOWN)
            table[mid] = model_caps.with_limits(entry, model_caps.limits_from_models_dev(source))
        out[provider] = dict(sorted(table.items()))
    return out


def specialist_kind(model: dict) -> str | None:
    mods = model.get("modalities") or {}
    inp, out = list(mods.get("input") or []), list(mods.get("output") or [])
    if out == ["audio"]:
        return "speech"
    if out == ["image"]:
        return "image"
    if inp == ["audio"] and out == ["text"]:
        return "transcription"
    if "embed" in f"{model.get('id')} {model.get('family')}".lower():
        return "embedding"
    return None


def embedding_details(mid: str, model: dict) -> dict:
    out: dict = {}
    cost = (model.get("cost") or {}).get("input")
    if isinstance(cost, (int, float)):
        out["price"] = {"per_million_input_tokens": float(cost)} if cost else {"free": True}
    context = model_caps.limits_from_models_dev(model).get("context")
    if context:
        out["context"] = context
    dimension = model_caps.embedding_dimension(mid, model.get("description"))
    if dimension:
        out["dimension"] = dimension
    return out


def specialists(payload: dict, old: dict | None = None) -> dict:
    """Speech, transcription, image generation and embedding models models.dev lists for each provider.
    A provider models.dev lists no models for keeps its entries from old."""
    out: dict[str, dict[str, dict]] = {}
    for provider, source in SOURCES.items():
        models = (payload.get(source) or {}).get("models") or {}
        if not models:
            out[provider] = dict((old or {}).get(provider) or {})
            continue
        table: dict[str, dict] = {}
        for mid, model in models.items():
            if not isinstance(model, dict) or model.get("status") == "deprecated":
                continue
            kind = specialist_kind(model)
            if kind is None:
                continue
            cost = model.get("cost") or {}
            inp, outp = cost.get("input"), cost.get("output")
            price = ({"per_million_tokens": [float(inp), float(outp)]}
                     if isinstance(inp, (int, float)) and isinstance(outp, (int, float)) else {})
            table[mid] = {"kind": kind, "price": price}
            if kind == "embedding":
                table[mid].update(embedding_details(mid, model))
        out[provider] = dict(sorted(table.items()))
    return out


def read_specialists() -> dict:
    return json.loads(SPECIALISTS.read_text(encoding="utf-8")) if SPECIALISTS.exists() else {}


def write_specialists(tables: dict) -> None:
    current = read_specialists()
    current.update(tables)
    SPECIALISTS.write_text(model_caps.dump(dict(sorted(current.items()))), encoding="utf-8")


def write_capabilities(tables: dict) -> None:
    current = json.loads(CAPABILITIES.read_text(encoding="utf-8")) if CAPABILITIES.exists() else {}
    current.update(tables)
    CAPABILITIES.write_text(model_caps.dump(current), encoding="utf-8")


def offline() -> int:
    """Rebuild the capability entries for the models already in the catalog without a fetch."""
    catalog = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.exists() else {}
    current = json.loads(CAPABILITIES.read_text(encoding="utf-8")) if CAPABILITIES.exists() else {}
    write_capabilities(model_caps.backfill(catalog, current))
    print(f"capabilities: {sum(len(v) for v in catalog.values())} provider models (offline)")
    return 0


def serialize(catalog: dict) -> str:
    return json.dumps(catalog, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    if "--offline" in sys.argv[1:]:
        return offline()
    try:
        payload = fetch()
    except (urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
        print(f"fetch failed: {exc}", file=sys.stderr)
        return 1

    old = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.exists() else {}
    new, kept = build_with_reasons(payload, old, dt.datetime.now(dt.UTC).date())
    if not any(new.values()):
        print("no models for any provider, refusing to clear the catalog", file=sys.stderr)
        return 1

    CATALOG.write_text(serialize(new), encoding="utf-8")
    old_prices = json.loads(PRICES.read_text(encoding="utf-8")) if PRICES.exists() else {}
    PRICES.write_text(serialize(prices(payload, new, old_prices)), encoding="utf-8")
    old_caps = json.loads(CAPABILITIES.read_text(encoding="utf-8")) if CAPABILITIES.exists() else {}
    write_capabilities(capabilities(payload, new, old_caps))
    special = specialists(payload, read_specialists())
    write_specialists(special)
    print("specialists: " + ", ".join(f"{p} {len(t)}" for p, t in special.items() if t))

    for provider, models in new.items():
        before = old.get(provider) or []
        if provider in kept:
            print(f"{provider}: {len(models)} models (kept old list: {kept[provider]})")
            continue
        added = [m for m in models if m not in before]
        removed = [m for m in before if m not in models]
        print(f"{provider}: {len(models)} models ({len(added)} added, {len(removed)} removed)")
        for m in added:
            print(f"  + {m}")
        for m in removed:
            print(f"  - {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
