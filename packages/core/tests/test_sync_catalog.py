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
