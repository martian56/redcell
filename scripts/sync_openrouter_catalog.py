"""Refresh the OpenRouter model catalog from the live OpenRouter API.

Fetches the public model list and keeps the current, tool-capable chat models
from the vendors REDCELL tracks, so a new frontier model (for example
meta/muse-wonder) shows up without being named here, while batch endpoints,
media models, and stale snapshots stay out. Standard library only, so CI runs
it with a bare `python` and no dependency install. Exits 0 whether or not the
catalog changed; a non-zero exit means the fetch or parse failed.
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
CATALOG = _CORE / "data" / "openrouter_models.json"
CAPABILITIES = _CORE / "data" / "model_capabilities.json"
PRICES = _CORE / "data" / "openrouter_prices.json"
PROVIDER = "openrouter"

_spec = importlib.util.spec_from_file_location("model_caps", _CORE / "model_caps.py")
assert _spec and _spec.loader
model_caps = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("model_caps", model_caps)
_spec.loader.exec_module(model_caps)

MODELS_URL = "https://openrouter.ai/api/v1/models"

# Vendors whose models belong in the catalog. OpenRouter lists hundreds of
# models; keeping the ones under these prefixes is what makes a new frontier
# model show up without naming it here.
VENDOR_PREFIXES = (
    "anthropic/",
    "openai/",
    "google/",
    "x-ai/",
    "deepseek/",
    "moonshotai/",
    "z-ai/",
    "qwen/",
    "mistralai/",
    "meta-llama/",
    "meta/",
    "nvidia/",
    "cohere/",
    "perplexity/",
    "microsoft/",
    "amazon/",
    # broadened so the catalog carries many more current, tool-capable models
    # from the rest of the serious labs, not only the sixteen above.
    "ai21/",
    "databricks/",
    "nousresearch/",
    "liquid/",
    "inception/",
    "minimax/",
    "minimaxai/",
    "stepfun-ai/",
    "baidu/",
    "tencent/",
    "01-ai/",
    "reka/",
    "inflection/",
    "arcee-ai/",
    "thudm/",
    "bytedance/",
    "opengvlab/",
    "allenai/",
    "tngtech/",
    "sarvamai/",
    "aion-labs/",
    "openrouter/",
)

# A worker drives tools, so the catalog only lists models that advertise tool
# calling and return text. Media and speech variants are excluded by name
# because an agent cannot drive them.
MEDIA_MARKERS = ("-image", "-audio", "-tts", "nano-banana", "lyria", "voxtral", "pixtral", "-vl", "-vision")

# Pinned date snapshots (…-2512, …-0902, …-2026-04-20) duplicate the rolling
# alias, so only the alias is kept.
DATE_SNAPSHOT = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{6}|\d{4}|\d{2}-\d{2})$")

# Only models released within this window, so retired generations drop off.
# A full year keeps the catalog broad while still shedding stale snapshots.
RECENT_DAYS = 365


def fetch_models() -> list[dict]:
    req = urllib.request.Request(MODELS_URL, headers={"User-Agent": "redcell-catalog-sync"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise ValueError("OpenRouter returned no model data")
    return [m for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)]


def keep(model: dict, cutoff: dt.datetime) -> bool:
    mid = model["id"]
    if not mid.startswith(VENDOR_PREFIXES):
        return False
    if mid.endswith(":free") or ":batch" in mid:
        return False
    if any(marker in mid for marker in MEDIA_MARKERS):
        return False
    if DATE_SNAPSHOT.search(mid):
        return False
    if "tools" not in (model.get("supported_parameters") or []):
        return False
    if "text" not in ((model.get("architecture") or {}).get("output_modalities") or []):
        return False
    created = model.get("created")
    if not created:
        return False
    return dt.datetime.fromtimestamp(created, dt.UTC) >= cutoff


def serialize(models: list[str]) -> str:
    return json.dumps(sorted(set(models)), indent=2, ensure_ascii=False) + "\n"


def capabilities(live: list[dict], kept: list[str], old: dict) -> dict:
    """Normalised modalities for the kept models: from OpenRouter's architecture fields, else the
    entry already on file, else the family rules."""
    by_id = {m["id"]: m for m in live}
    table: dict[str, dict] = {}
    for mid in kept:
        source = by_id.get(mid) or {}
        entry = model_caps.from_openrouter(source)
        entry = entry or (old.get(mid) or model_caps.family(mid) or dict(model_caps.UNKNOWN))
        table[mid] = model_caps.with_limits(entry, model_caps.limits_from_openrouter(source))
    return dict(sorted(table.items()))


def _per_million(value) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return round(price * 1_000_000, 6) if price >= 0 else None


def prices(live: list[dict], kept: list[str], old: dict) -> dict:
    """USD per million tokens for each kept model: prompt and completion, plus image and audio input
    where OpenRouter prices them separately. A model missing from the response keeps its old entry."""
    by_id = {m["id"]: m for m in live}
    table: dict[str, dict] = {}
    for mid in kept:
        pricing = (by_id.get(mid) or {}).get("pricing") or {}
        inp, out = _per_million(pricing.get("prompt")), _per_million(pricing.get("completion"))
        if inp is None or out is None:
            if mid in old:
                table[mid] = old[mid]
            continue
        entry = {"input": inp, "output": out}
        for key in ("image", "audio"):
            extra = _per_million(pricing.get(key))
            if extra:
                entry[key] = extra
        table[mid] = entry
    return dict(sorted(table.items()))


def write_capabilities(table: dict) -> None:
    current = json.loads(CAPABILITIES.read_text(encoding="utf-8")) if CAPABILITIES.exists() else {}
    current[PROVIDER] = table
    CAPABILITIES.write_text(model_caps.dump(current), encoding="utf-8")


def offline() -> int:
    """Rebuild the capability entries for the models already in the catalog without a fetch."""
    kept = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.exists() else []
    current = json.loads(CAPABILITIES.read_text(encoding="utf-8")) if CAPABILITIES.exists() else {}
    write_capabilities(model_caps.backfill({PROVIDER: kept}, current)[PROVIDER])
    print(f"capabilities: {len(kept)} openrouter models (offline)")
    return 0


def main() -> int:
    if "--offline" in sys.argv[1:]:
        return offline()
    try:
        live = fetch_models()
    except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"fetch failed: {exc}", file=sys.stderr)
        return 1

    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=RECENT_DAYS)
    kept = sorted({m["id"] for m in live if keep(m, cutoff)})
    if not kept:
        print("no tracked models in the OpenRouter response, refusing to clear the catalog", file=sys.stderr)
        return 1

    old = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.exists() else []
    added = [m for m in kept if m not in old]
    removed = [m for m in old if m not in kept]

    CATALOG.write_text(serialize(kept), encoding="utf-8")
    current = json.loads(CAPABILITIES.read_text(encoding="utf-8")) if CAPABILITIES.exists() else {}
    write_capabilities(capabilities(live, kept, current.get(PROVIDER) or {}))
    old_prices = json.loads(PRICES.read_text(encoding="utf-8")) if PRICES.exists() else {}
    PRICES.write_text(model_caps.dump({PROVIDER: prices(live, kept, old_prices.get(PROVIDER) or {})}),
                      encoding="utf-8")

    print(f"catalog: {len(kept)} models ({len(added)} added, {len(removed)} removed)")
    for m in added:
        print(f"  + {m}")
    for m in removed:
        print(f"  - {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
