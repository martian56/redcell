"""Model capabilities: normalised from both sync sources, with family rules and specialist overrides."""


import importlib.util
import json
import sys
from pathlib import Path

from redcell_core import model_caps, model_info

_ROOT = Path(__file__).resolve().parents[3]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, mod)
    spec.loader.exec_module(mod)
    return mod


def test_openrouter_modalities_are_normalised():
    entry = model_caps.from_openrouter({"architecture": {
        "input_modalities": ["text", "image", "file", "audio", "video", "hologram"],
        "output_modalities": ["text", "image"]}})
    assert entry == {"input": ["text", "image", "file", "audio", "video"], "output": ["text", "image"]}


def test_openrouter_embeddings_are_tagged():
    entry = model_caps.from_openrouter({"architecture": {"input_modalities": ["text"],
                                                          "output_modalities": ["embeddings"]}})
    assert entry is not None and entry["tasks"] == ["embeddings"]


def test_openrouter_without_architecture_says_nothing():
    assert model_caps.from_openrouter({"id": "x"}) is None


def test_models_dev_pdf_becomes_file():
    entry = model_caps.from_models_dev({"modalities": {"input": ["text", "image", "pdf"], "output": ["text"]}})
    assert entry == {"input": ["text", "image", "file"], "output": ["text"]}


def test_models_dev_attachment_flag_implies_files_for_vision_models():
    entry = model_caps.from_models_dev({"attachment": True, "modalities": {"input": ["text", "image"],
                                                                           "output": ["text"]}})
    assert entry is not None and "file" in entry["input"]


def test_family_rules_cover_well_known_models():
    assert model_caps.family("claude-opus-5-5")["input"] == ["text", "image", "file"]
    assert "audio" in model_caps.family("google/gemini-3.6-flash")["input"]
    assert model_caps.family("openai/gpt-oss-120b")["input"] == ["text"]
    assert model_caps.family("deepseek-v4-pro") is None


def test_caps_prefers_synced_data_then_family_then_text():
    synced = model_caps.caps("anthropic", "claude-opus-5-5")
    assert synced.source == "catalog" and synced.takes("image")
    fam = model_caps.caps("anthropic", "claude-opus-9")
    assert fam.source == "family" and fam.takes("file")
    plain = model_caps.caps("deepseek", "deepseek-v4-pro")
    assert plain.input == ("text",) and not plain.takes("image") and plain.known
    guess = model_caps.caps("acme", "mystery-9")
    assert guess.source == "unknown" and not guess.known


def test_specialists_are_not_chat_models():
    stt = model_caps.caps("openai", "whisper-1")
    assert stt.kind == "transcription" and "speech_to_text" in stt.tasks and stt.takes("audio")
    tts = model_caps.specialist("openai", "tts-1")
    assert tts is not None and tts.gives("audio") and tts.kind == "speech"
    provider_models = json.loads((model_caps.CAPABILITIES_FILE.parent / "provider_models.json")
                                 .read_text(encoding="utf-8"))
    chat_ids = {m for ids in provider_models.values() for m in ids}
    assert not chat_ids & {s.model for s in model_caps.specialists()}


def test_every_catalog_model_has_capabilities():
    data = json.loads(model_caps.CAPABILITIES_FILE.read_text(encoding="utf-8"))
    provider_models = json.loads((model_caps.CAPABILITIES_FILE.parent / "provider_models.json")
                                 .read_text(encoding="utf-8"))
    openrouter = json.loads((model_caps.CAPABILITIES_FILE.parent / "openrouter_models.json")
                            .read_text(encoding="utf-8"))
    for provider, ids in provider_models.items():
        assert set(ids) <= set(data[provider]), provider
    assert set(openrouter) <= set(data["openrouter"])


def test_backfill_keeps_synced_entries_and_fills_the_rest():
    existing = {"openai": {"gpt-6-sol": {"input": ["text", "audio"], "output": ["text"]}}}
    out = model_caps.backfill({"openai": ["gpt-6-sol", "gpt-5.5", "mystery-1"]}, existing)
    assert out["openai"]["gpt-6-sol"]["input"] == ["text", "audio"]
    assert out["openai"]["gpt-5.5"]["input"] == ["text", "image", "file"]
    assert out["openai"]["mystery-1"] == {"input": ["text"], "output": ["text"], "unknown": True}


def test_dump_is_valid_json_one_model_per_line():
    text = model_caps.dump({"b": {"m2": {"input": ["text"], "output": ["text"]}},
                            "a": {"m1": {"input": ["text", "image"], "output": ["text"]}}})
    assert json.loads(text) == {"a": {"m1": {"input": ["text", "image"], "output": ["text"]}},
                                "b": {"m2": {"input": ["text"], "output": ["text"]}}}
    assert '"m1": {"input": ["text", "image"], "output": ["text"]}' in text


def test_openrouter_sync_takes_modalities_from_the_source():
    sync = _load("sync_openrouter_catalog")
    live = [{"id": "anthropic/claude-x", "architecture": {"input_modalities": ["text", "image"],
                                                          "output_modalities": ["text"]}},
            {"id": "deepseek/deepseek-x", "architecture": {}}]
    table = sync.capabilities(live, ["anthropic/claude-x", "deepseek/deepseek-x"], {})
    assert table["anthropic/claude-x"]["input"] == ["text", "image"]
    assert table["deepseek/deepseek-x"] == {"input": ["text"], "output": ["text"], "unknown": True}


def test_provider_sync_takes_modalities_from_models_dev():
    sync = _load("sync_provider_catalog")
    payload = {"openai": {"models": {"gpt-x": {"modalities": {"input": ["text", "image", "pdf"],
                                                               "output": ["text"]}}}}}
    out = sync.capabilities(payload, {"openai": ["gpt-x"]}, {})
    assert out["openai"]["gpt-x"] == {"input": ["text", "image", "file"], "output": ["text"]}




def test_context_windows_come_from_both_sources():
    assert model_caps.limits_from_openrouter({"context_length": 1048576,
                                              "top_provider": {"max_completion_tokens": 65536}}) == {
        "context": 1048576, "max_output": 65536}
    assert model_caps.limits_from_models_dev({"limit": {"context": 200000, "output": 0}}) == {"context": 200000}
    assert model_caps.limits_from_models_dev({}) == {}
    assert model_caps.with_limits({"input": ["text"], "context": 5}, {}) == {"input": ["text"], "context": 5}
    sync = _load("sync_openrouter_catalog")
    table = sync.capabilities([{"id": "a/b", "context_length": 8192, "architecture": {"input_modalities": ["text"]}}],
                              ["a/b"], {})
    assert table["a/b"]["context"] == 8192 and "max_output" not in table["a/b"]


def test_caps_carry_the_context_window():
    ember = model_caps.caps("openrouter", "meta/muse-ember")
    assert ember.context and ember.context >= 1_000_000
    assert model_caps.caps("acme", "mystery-9").context is None


def test_embedding_models_are_listed_apart_from_chat_models():
    caps = model_caps.caps("openai", "text-embedding-3-small")
    assert (caps.kind, caps.dimension, caps.context) == ("embedding", 1536, 8191)
    assert caps.tasks == ("embeddings",) and caps.output == ()
    assert model_info.describe("openai", "OpenAI", "text-embedding-3-small")["price_note"] == "$0.02 per million tokens"
    assert model_caps.caps("ollama", "nomic-embed-text").price == {"free": True}


def test_the_dimension_comes_from_the_known_table_or_the_description():
    assert model_caps.embedding_dimension("openai/text-embedding-3-large") == 3072
    assert model_caps.embedding_dimension("acme/e", "returns fixed 1,536-dimension vectors") == 1536
    assert model_caps.embedding_dimension("acme/e", "maps text to a 768-dimensional space") == 768
    assert model_caps.embedding_dimension("acme/e", "a good model") is None


def test_a_dated_id_that_is_not_listed_uses_the_entry_without_the_date():
    from redcell_core import model_caps
    from redcell_core.engine import pricing

    assert model_caps.undated("vendor/model-x-1214") == "vendor/model-x"
    assert model_caps.undated("vendor/model-x-1214:tee") == "vendor/model-x:tee"
    assert model_caps.undated("vendor/model-x-2026-04-20") == "vendor/model-x"
    assert model_caps.undated("vendor/model-x") == "vendor/model-x"

    listed = model_caps.caps("openrouter", "deepseek/deepseek-v4.1-flash")
    dated = model_caps.caps("openrouter", "deepseek/deepseek-v4.1-flash-0101")
    assert listed.context and dated.context == listed.context
    assert dated.source == "catalog"

    assert pricing.price_for("deepseek/deepseek-v4.1-flash-0101", "openrouter") == pricing.price_for(
        "deepseek/deepseek-v4.1-flash", "openrouter")
    assert pricing.exact_price("deepseek/deepseek-v4.1-flash-0101", "openrouter") is None


def test_the_listed_snapshot_keeps_its_own_price():
    from redcell_core import model_caps
    from redcell_core.engine import pricing

    listed = pricing.SYNCED["openrouter"]["deepseek/deepseek-v4.1-flash-1214"]
    assert pricing.price_for("deepseek/deepseek-v4.1-flash-1214", "openrouter") == listed
    assert model_caps.caps("openrouter", "deepseek/deepseek-v4.1-flash-1214").context == 1048576


def test_a_dated_variant_that_left_the_list_uses_the_plain_model():
    from redcell_core import model_caps
    from redcell_core.engine import pricing

    gone = "deepseek/deepseek-v4.1-flash-1017:tee"
    assert model_caps.caps("openrouter", gone).context == model_caps.caps("openrouter", "deepseek/deepseek-v4.1-flash").context
    assert pricing.price_for(gone, "openrouter") == pricing.price_for("deepseek/deepseek-v4.1-flash", "openrouter")
