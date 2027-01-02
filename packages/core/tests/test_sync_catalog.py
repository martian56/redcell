"""The OpenRouter catalog sync keeps current, tool-capable text models broadly."""

import datetime as dt
import importlib.util
from pathlib import Path

_SPEC_PATH = Path(__file__).resolve().parents[3] / "scripts" / "sync_openrouter_catalog.py"
_spec = importlib.util.spec_from_file_location("sync_openrouter_catalog", _SPEC_PATH)
assert _spec and _spec.loader
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)

NOW = dt.datetime.now(dt.UTC)
CUTOFF = NOW - dt.timedelta(days=sync.RECENT_DAYS)


def _model(mid: str, *, tools: bool = True, text: bool = True, age_days: int = 10) -> dict:
    return {
        "id": mid,
        "created": int((NOW - dt.timedelta(days=age_days)).timestamp()),
        "supported_parameters": ["tools"] if tools else [],
        "architecture": {"output_modalities": ["text"] if text else ["image"]},
    }


def test_window_is_broad():
    assert sync.RECENT_DAYS >= 365


def test_newly_tracked_vendor_is_kept():
    assert sync.keep(_model("ai21/jamba-2"), CUTOFF) is True
    assert sync.keep(_model("minimax/minimax-m2"), CUTOFF) is True


def test_core_vendor_still_kept():
    assert sync.keep(_model("anthropic/claude-opus-5"), CUTOFF) is True


def test_untracked_vendor_dropped():
    assert sync.keep(_model("someroleplaylab/erotic-13b"), CUTOFF) is False


def test_non_tool_and_media_and_free_dropped():
    assert sync.keep(_model("openai/gpt-x", tools=False), CUTOFF) is False
    assert sync.keep(_model("google/gemini-image"), CUTOFF) is False
    assert sync.keep(_model("openai/gpt-x", text=False), CUTOFF) is False
    assert sync.keep(_model("anthropic/claude-opus-5:free"), CUTOFF) is False


def test_stale_model_dropped():
    assert sync.keep(_model("openai/gpt-old", age_days=sync.RECENT_DAYS + 30), CUTOFF) is False


def test_prices_are_kept_per_million_tokens_with_image_and_audio():
    live = [{"id": "google/g", "pricing": {"prompt": "0.00000025", "completion": "0.0000015",
                                           "image": "0.00000025", "audio": "0.0000005"}},
            {"id": "meta/m", "pricing": {"prompt": "0.0000001", "completion": "0.0000005"}},
            {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}}]
    table = sync.prices(live, ["google/g", "meta/m", "openrouter/auto", "gone/x"], {"gone/x": {"input": 1, "output": 2}})
    assert table["google/g"] == {"input": 0.25, "output": 1.5, "image": 0.25, "audio": 0.5}
    assert table["meta/m"] == {"input": 0.1, "output": 0.5}
    assert "openrouter/auto" not in table and table["gone/x"] == {"input": 1, "output": 2}


def test_specialist_prices_keep_the_source_unit():
    assert sync.specialist_price("speech", {"prompt": "0.000015", "completion": "0"}) == {"per_million_chars": 15.0}
    assert sync.specialist_price("speech", {"prompt": "0", "completion": "0.0025"}) == {"per_second": 0.0025}
    assert sync.specialist_price("speech", {"prompt": "0.0000005", "completion": "0.00001"}) == {
        "per_million_tokens": [0.5, 10.0]}
    assert sync.specialist_price("transcription", {"prompt": "0.0001", "completion": "0"}) == {"per_minute": 0.006}
    assert sync.specialist_price("transcription", {"prompt": "0.36", "completion": "0"}) == {}
    assert sync.specialist_price("transcription", {"prompt": "0.00000125", "completion": "0.000005"}) == {
        "per_million_tokens": [1.25, 5.0]}
    assert sync.specialist_price("image", {"image": "0.003", "image_output": "0.000004"}) == {
        "per_image": 0.003, "per_million_image_tokens": 4.0}
    assert sync.specialist_price("speech", {}) == {"free": True}


def test_specialists_come_from_the_full_list_with_voices():
    live = [
        {"id": "acme/tts", "architecture": {"output_modalities": ["speech"]}, "pricing": {"prompt": "0.00001"}},
        {"id": "acme/stt", "architecture": {"output_modalities": ["transcription"]}, "pricing": {"prompt": "0.0001"}},
        {"id": "acme/stt:batch", "architecture": {"output_modalities": ["transcription"]}, "pricing": {}},
        {"id": "acme/img", "architecture": {"output_modalities": ["image"]}, "pricing": {"image": "0.01"}},
        {"id": "acme/embed", "architecture": {"output_modalities": ["embeddings"]}, "context_length": 512,
         "description": "Maps text to 1,024-dimension vectors.", "pricing": {"prompt": "0.00000002"}},
        {"id": "acme/embed:free", "architecture": {"output_modalities": ["embeddings"]}, "pricing": {}},
        {"id": "acme/chat", "architecture": {"output_modalities": ["text"]}, "pricing": {}},
        {"id": "acme/music", "architecture": {"output_modalities": ["audio", "text"]}, "pricing": {}},
    ]
    speech = [{"id": "acme/tts", "output_modalities": [{"type": "speech", "supported_parameters": {
        "voice": {"type": "enum", "values": ["nova", "echo"]},
        "response_format": {"type": "enum", "values": ["mp3", "pcm"]}}}]}]
    table = sync.specialists(live, speech)
    assert set(table) == {"acme/tts", "acme/stt", "acme/img", "acme/embed"}
    assert table["acme/embed"] == {"kind": "embedding", "price": {"per_million_input_tokens": 0.02}, "context": 512,
                                   "dimension": 1024}
    assert table["acme/tts"] == {"kind": "speech", "price": {"per_million_chars": 10.0}, "voices": ["nova", "echo"],
                                 "formats": ["mp3", "pcm"]}
    assert table["acme/stt"]["kind"] == "transcription" and table["acme/img"]["price"] == {"per_image": 0.01}


def test_voices_on_file_stay_when_the_speech_models_request_returns_nothing():
    live = [{"id": "acme/tts", "architecture": {"output_modalities": ["speech"]}, "pricing": {"prompt": "0.00001"}},
            {"id": "acme/new-tts", "architecture": {"output_modalities": ["speech"]}, "pricing": {"prompt": "0.00001"}}]
    old = {"acme/tts": {"kind": "speech", "voices": ["nova", "echo"], "formats": ["mp3"]}}
    table = sync.specialists(live, [], old)
    assert table["acme/tts"]["voices"] == ["nova", "echo"] and table["acme/tts"]["formats"] == ["mp3"]
    assert table["acme/new-tts"]["voices"] == [] and table["acme/new-tts"]["formats"] == []
    speech = [{"id": "acme/tts", "output_modalities": [{"type": "speech", "supported_parameters": {
        "voice": {"type": "enum", "values": ["alloy"]}, "response_format": {"type": "enum", "values": ["wav"]}}}]}]
    assert sync.specialists(live, speech, old)["acme/tts"]["voices"] == ["alloy"]


def _snapshot(mid: str, slug: str, age_days: int) -> dict:
    return {**_model(mid, age_days=age_days), "canonical_slug": slug}


def _kept(live: list[dict]) -> set[str]:
    fresh = sync.fresh_snapshots(live)
    return {m["id"] for m in live if sync.keep(m, CUTOFF, fresh)}


def test_a_dated_copy_of_the_rolling_model_is_dropped():
    live = [_snapshot("openai/gpt-x", "openai/gpt-x-20260910", 90), _snapshot("openai/gpt-x-0910", "openai/gpt-x-20260910", 90)]
    assert _kept(live) == {"openai/gpt-x"}


def test_the_newest_snapshot_is_kept_when_the_rolling_model_is_older():
    live = [
        _snapshot("deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash-20260910", 100),
        _snapshot("deepseek/deepseek-v4.1-flash-1017", "deepseek/deepseek-v4.1-flash-20261017", 60),
        _snapshot("deepseek/deepseek-v4.1-flash-1214", "deepseek/deepseek-v4.1-flash-20261214", 5),
    ]
    assert _kept(live) == {"deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash-1214"}


def test_a_variant_follows_the_same_rule_as_the_plain_id():
    live = [
        _snapshot("deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash-20260910", 100),
        _snapshot("deepseek/deepseek-v4.1-flash-1017:tee", "deepseek/deepseek-v4.1-flash-20261017", 60),
        _snapshot("deepseek/deepseek-v4.1-flash-1214:tee", "deepseek/deepseek-v4.1-flash-20261214", 5),
        _snapshot("deepseek/deepseek-v4.1-flash-1214", "deepseek/deepseek-v4.1-flash-20261214", 5),
    ]
    assert _kept(live) == {
        "deepseek/deepseek-v4.1-flash",
        "deepseek/deepseek-v4.1-flash-1214",
        "deepseek/deepseek-v4.1-flash-1214:tee",
    }


def test_a_dated_model_without_a_rolling_id_is_kept_once():
    live = [_snapshot("mistralai/new-2611", "mistralai/new-2611", 20), _snapshot("mistralai/new-2609", "mistralai/new-2609", 80)]
    assert _kept(live) == {"mistralai/new-2611"}


def test_an_older_snapshot_than_the_rolling_model_is_dropped():
    live = [_snapshot("openai/gpt-x", "openai/gpt-x-20261201", 20), _snapshot("openai/gpt-x-0910", "openai/gpt-x-20260910", 100)]
    assert _kept(live) == {"openai/gpt-x"}


def test_a_dated_id_is_dropped_without_the_list_of_fresh_snapshots():
    assert sync.keep(_model("openai/gpt-x-0910"), CUTOFF) is False
    assert sync.keep(_model("openai/gpt-x-0910:tee"), CUTOFF) is False
