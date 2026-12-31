"""The provider catalog sync keeps current, tool-capable models per direct provider."""

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("sync_provider_catalog", _ROOT / "scripts" / "sync_provider_catalog.py")
assert _spec and _spec.loader
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)

TODAY = dt.date(2026, 12, 18)


def _model(mid: str, *, tools: bool = True, released: str = "2026-11-01", status: str | None = None,
           output: str = "text", cost: tuple[float, float] | None = (1.0, 2.0)) -> dict:
    m = {"id": mid, "tool_call": tools, "release_date": released, "modalities": {"output": [output]}}
    if status:
        m["status"] = status
    if cost:
        m["cost"] = {"input": cost[0], "output": cost[1]}
    return m


def _models(*items: dict) -> dict:
    return {m["id"]: m for m in items}


def test_newest_first_and_filters():
    models = _models(
        _model("alpha-2", released="2026-12-01"),
        _model("alpha-1", released="2026-06-01"),
        _model("alpha-0", released="2026-05-01"),
        _model("alpha-mini", released="2026-04-01"),
        _model("old-one", released="2024-01-01"),
        _model("no-tools", tools=False),
        _model("retired", status="deprecated"),
        _model("alpha-image", output="image"),
        _model("alpha-2-healthcare"),
    )
    assert sync.select("openai", models, TODAY) == ["alpha-2", "alpha-1", "alpha-0", "alpha-mini"]


def test_snapshot_and_spelling_duplicates_are_dropped():
    models = _models(
        _model("beta-1", released="2026-12-01"),
        _model("beta-1-1214", released="2026-12-02"),
        _model("beta-1-fast", released="2026-12-03"),
        _model("code-1.0", released="2026-11-01"),
        _model("code-1-0", released="2026-11-01"),
        _model("gamma-0309-reasoning", released="2026-10-01"),
    )
    picked = sync.select("openai", models, TODAY)
    assert "beta-1" in picked and "beta-1-1214" not in picked and "beta-1-fast" not in picked
    assert len([m for m in picked if m.startswith("code-1")]) == 1
    assert "gamma-0309-reasoning" in picked


def test_thin_provider_falls_back_to_older_models():
    models = _models(_model("new", released="2026-12-01"), _model("older", released="2025-01-01"),
                     _model("oldest", released="2024-01-01"))
    assert sync.select("groq", models, TODAY) == ["new", "older", "oldest"]


def test_new_models_never_push_out_ones_the_provider_still_lists():
    before = [_model(f"alpha-{i}x", released=f"2026-06-{i + 1:02}") for i in range(28)]
    after = [*before, *(_model(f"beta-{i}x", released="2026-12-10") for i in range(10))]
    listed = sync.select("qwen", _models(*before), TODAY)
    assert len(listed) == 28
    picked = sync.select("qwen", _models(*after), TODAY)
    assert picked[10:] == listed and all(m.startswith("beta-") for m in picked[:10])


def test_models_stay_for_two_years_unless_deprecated():
    current = [_model(f"alpha-{i}x") for i in range(5)]
    models = _models(*current, _model("last-year", released="2025-02-01"),
                     _model("too-old", released="2024-12-01"),
                     _model("last-year-retired", released="2025-02-01", status="deprecated"))
    picked = sync.select("openai", models, TODAY)
    assert picked[-1] == "last-year" and len(picked) == 6


def test_fireworks_routers_are_dropped():
    models = _models(_model("accounts/fireworks/models/glm-5p3"), _model("accounts/fireworks/routers/glm-latest"))
    assert sync.select("fireworks", models, TODAY) == ["accounts/fireworks/models/glm-5p3"]


def test_empty_provider_keeps_its_old_list_and_prices():
    payload = {"openai": {"models": _models(_model("alpha-2"), _model("alpha-1"), _model("a0"), _model("a9"))}}
    old = {"perplexity": ["sonar-pro"]}
    catalog = sync.build(payload, old, TODAY)
    assert catalog["perplexity"] == ["sonar-pro"]
    assert catalog["anthropic"] == []
    table = sync.prices(payload, catalog, {"perplexity": {"sonar-pro": [3.0, 15.0]}})
    assert table["perplexity"] == {"sonar-pro": [3.0, 15.0]}
    assert table["openai"]["alpha-2"] == [1.0, 2.0]


def test_checked_in_catalog_covers_every_direct_provider():
    data = _ROOT / "packages" / "core" / "redcell_core" / "data"
    catalog = json.loads((data / "provider_models.json").read_text(encoding="utf-8"))
    assert set(catalog) == set(sync.SOURCES)
    assert all(catalog[p] for p in catalog)
    assert all(len(set(catalog[p])) == len(catalog[p]) for p in catalog)


def test_seed_uses_the_synced_lists():
    from redcell_core import seed

    by_id = {p["id"]: p for p in seed.PROVIDERS}
    assert set(sync.SOURCES) <= set(by_id)
    for provider in sync.SOURCES:
        assert by_id[provider]["models"] == seed._PROVIDER_MODELS[provider]
    assert by_id["custom"]["models"] == []


def test_synced_price_wins_over_the_family_guess():
    from redcell_core.engine import pricing

    provider, table = next((p, t) for p, t in pricing.SYNCED.items() if t)
    model, price = next(iter(table.items()))
    assert pricing.price_for(model.upper(), provider) == price
    assert pricing.price_for("claude-opus-5") == (5.0, 25.0)


def test_models_dev_speech_and_transcription_models_become_specialists():
    assert sync.specialist_kind({"modalities": {"input": ["text"], "output": ["audio"]}}) == "speech"
    assert sync.specialist_kind({"modalities": {"input": ["audio"], "output": ["text"]}}) == "transcription"
    assert sync.specialist_kind({"modalities": {"input": ["text"], "output": ["image"]}}) == "image"
    assert sync.specialist_kind({"modalities": {"input": ["text", "audio"], "output": ["text"]}}) is None
    payload = {"groq": {"models": {"whisper-x": {"modalities": {"input": ["audio"], "output": ["text"]},
                                                 "cost": {"input": 0.1, "output": 0.0}},
                                   "old-tts": {"status": "deprecated",
                                               "modalities": {"input": ["text"], "output": ["audio"]}}}}}
    out = sync.specialists(payload)
    assert out["groq"] == {"whisper-x": {"kind": "transcription", "price": {"per_million_tokens": [0.1, 0.0]}}}


def test_models_dev_embedding_models_carry_price_context_and_dimension():
    text = {"input": ["text"], "output": ["text"]}
    payload = {"openai": {"models": {
        "text-embedding-3-small": {"id": "text-embedding-3-small", "family": "text-embedding", "modalities": text,
                                   "cost": {"input": 0.02, "output": 0}, "limit": {"context": 8191}},
        "gpt-x": {"id": "gpt-x", "family": "gpt", "modalities": text}}}}
    assert sync.specialists(payload)["openai"] == {"text-embedding-3-small": {
        "kind": "embedding", "price": {"per_million_input_tokens": 0.02}, "context": 8191, "dimension": 1536}}


def test_a_provider_models_dev_leaves_out_keeps_its_old_specialists():
    old = {"groq": {"whisper-x": {"kind": "transcription", "price": {}}},
           "mistral": {"voxtral": {"kind": "speech", "price": {}}},
           "openai": {"gone": {"kind": "image", "price": {}}}}
    text = {"input": ["text"], "output": ["text"]}
    payload = {"mistral": {"models": {}},
               "openai": {"models": {"text-embedding-3-small": {"id": "text-embedding-3-small", "modalities": text}}}}
    out = sync.specialists(payload, old)
    assert out["groq"] == old["groq"] and out["groq"] is not old["groq"]
    assert out["mistral"] == old["mistral"]
    assert list(out["openai"]) == ["text-embedding-3-small"]
    assert sync.specialists(payload)["groq"] == {}


def _run_main(monkeypatch, tmp_path: Path, old: dict, payload: dict) -> tuple[int, dict]:
    catalog_path = tmp_path / "provider_models.json"
    catalog_path.write_text(json.dumps(old), encoding="utf-8")
    monkeypatch.setattr(sync, "CATALOG", catalog_path)
    monkeypatch.setattr(sync, "PRICES", tmp_path / "provider_prices.json")
    monkeypatch.setattr(sync, "CAPABILITIES", tmp_path / "model_capabilities.json")
    monkeypatch.setattr(sync, "SPECIALISTS", tmp_path / "specialists.json")
    monkeypatch.setattr(sync, "fetch", lambda: payload)
    monkeypatch.setattr("sys.argv", ["sync_provider_catalog.py"])
    rc = sync.main()
    return rc, json.loads(catalog_path.read_text(encoding="utf-8"))


def test_main_reports_missing_provider_that_kept_old_list(monkeypatch, tmp_path, capsys):
    old = {"perplexity": ["sonar-pro", "sonar-reasoning"], "openai": ["alpha-1"]}
    payload = {"openai": {"models": _models(_model("alpha-1"))}}
    rc, written = _run_main(monkeypatch, tmp_path, old, payload)
    out = capsys.readouterr().out
    assert rc == 0
    assert written["perplexity"] == ["sonar-pro", "sonar-reasoning"]
    assert "perplexity: 2 models (kept old list: provider missing from response)" in out
    assert "openai: 1 models (0 added, 0 removed)" in out
    assert "anthropic: 0 models (0 added, 0 removed)" in out


def test_main_reports_all_deprecated_provider_that_kept_old_list(monkeypatch, tmp_path, capsys):
    old = {"perplexity": ["sonar-pro", "sonar-reasoning"]}
    payload = {"perplexity": {"models": _models(
        _model("sonar-pro", status="deprecated"),
        _model("sonar-reasoning", status="deprecated"),
    )}}
    rc, written = _run_main(monkeypatch, tmp_path, old, payload)
    out = capsys.readouterr().out
    assert rc == 0
    assert written["perplexity"] == ["sonar-pro", "sonar-reasoning"]
    assert "perplexity: 2 models (kept old list: all models deprecated)" in out


@pytest.mark.parametrize(("entry", "reason"), [
    ("not-a-dict", "provider missing from response"),
    ({"models": ["command-r"]}, "no models in response"),
])
def test_main_survives_a_malformed_provider_entry(monkeypatch, tmp_path, capsys, entry, reason):
    old = {"cohere": ["command-r"], "openai": ["alpha-1"]}
    payload = {"cohere": entry, "openai": {"models": _models(_model("alpha-1"))}}
    rc, written = _run_main(monkeypatch, tmp_path, old, payload)
    out = capsys.readouterr().out
    assert rc == 0
    assert written["cohere"] == ["command-r"]
    assert f"cohere: 1 models (kept old list: {reason})" in out
    for name in ("provider_prices.json", "model_capabilities.json", "specialists.json"):
        assert (tmp_path / name).exists()


def test_kept_reason_and_build_with_reasons_edge_cases():
    old = {
        "cohere": ["command-r"],
        "mistral": ["mistral-large"],
        "groq": ["llama-3"],
        "xai": ["grok-2"],
        "perplexity": ["sonar-pro"],
        "openai": ["alpha-1"],
    }
    payload = {
        "cohere": "not-a-dict",
        "mistral": {"models": {}},
        "groq": {"models": _models(_model("llama-img", output="image"))},
        "xai": {"models": {"old": _model("old", status="deprecated"), "bad": "ignored"}},
        "perplexity": {"models": _models(
            _model("sonar-old", status="deprecated"),
            _model("sonar-img", output="image"),
        )},
        "openai": {"models": _models(_model("alpha-1"))},
    }
    catalog, kept = sync.build_with_reasons(payload, old, TODAY)
    assert catalog["cohere"] == ["command-r"]
    assert catalog["mistral"] == ["mistral-large"]
    assert catalog["groq"] == ["llama-3"]
    assert catalog["xai"] == ["grok-2"]
    assert catalog["perplexity"] == ["sonar-pro"]
    assert catalog["openai"] == ["alpha-1"]
    assert kept == {
        "cohere": "provider missing from response",
        "mistral": "no models in response",
        "groq": "no usable models",
        "xai": "all models deprecated",
        "perplexity": "no usable models",
    }
    assert "openai" not in kept
    assert sync.build(payload, old, TODAY) == catalog
