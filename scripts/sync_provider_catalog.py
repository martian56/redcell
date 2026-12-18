"""Refresh the model lists of the direct providers from the public models.dev database.

OpenRouter has its own sync script. This one covers the providers REDCELL talks
to directly (OpenAI, Anthropic, Google and so on), whose model ids differ from
the OpenRouter ones. Standard library only, so CI runs it with a bare `python`.
Exits 0 whether or not the catalog changed; a non-zero exit means the fetch or
parse failed. A provider whose refreshed list comes back empty keeps its old one.
Prices (USD per 1M input and output tokens) are written next to the model lists.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

_DATA = Path(__file__).resolve().parents[1] / "packages" / "core" / "redcell_core" / "data"
CATALOG = _DATA / "provider_models.json"
PRICES = _DATA / "provider_prices.json"

MODELS_URL = "https://models.dev/api.json"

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

RECENT_DAYS = 365
MAX_MODELS = 24
MIN_MODELS = 4

EXCLUDE_MARKERS = (
    "-image", "-audio", "-tts", "-live", "-realtime", "-transcribe", "embed", "rerank", "moderation",
    "deep-research", "customtools", "-healthcare", "-legal", "-omni", "-vl", "-vision", "guard",
    "/routers/", "-spot", "-flex",
)

DATE_SNAPSHOT = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{6}|\d{4}|\d{2}-\d{4})$")


def fetch() -> dict:
    req = urllib.request.Request(MODELS_URL, headers={"User-Agent": "redcell-catalog-sync"})
    with urllib.request.urlopen(req, timeout=60) as resp:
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
    return ids[:MAX_MODELS]


def build(payload: dict, old: dict, today: dt.date) -> dict:
    out: dict[str, list[str]] = {}
    for provider, source in SOURCES.items():
        models = (payload.get(source) or {}).get("models") or {}
        picked = select(provider, models, today) if isinstance(models, dict) else []
        out[provider] = picked or list(old.get(provider) or [])
    return out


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


def serialize(catalog: dict) -> str:
    return json.dumps(catalog, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    try:
        payload = fetch()
    except (urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
        print(f"fetch failed: {exc}", file=sys.stderr)
        return 1

    old = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.exists() else {}
    new = build(payload, old, dt.datetime.now(dt.UTC).date())
    if not any(new.values()):
        print("no models for any provider, refusing to clear the catalog", file=sys.stderr)
        return 1

    CATALOG.write_text(serialize(new), encoding="utf-8")
    old_prices = json.loads(PRICES.read_text(encoding="utf-8")) if PRICES.exists() else {}
    PRICES.write_text(serialize(prices(payload, new, old_prices)), encoding="utf-8")

    for provider, models in new.items():
        before = old.get(provider) or []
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
