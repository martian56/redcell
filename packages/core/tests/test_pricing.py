"""Cost resolution: OpenRouter real cost first, then LiteLLM, then the table."""

from types import SimpleNamespace

import litellm
import pytest
from redcell_core.engine.llm import LlmClient, _usage, _usage_cost
from redcell_core.engine.pricing import estimate_cost, price_for
from redcell_core.schemas import LlmSettings


def test_price_exact():
    assert price_for("claude-opus-5") == (5.0, 25.0)


def test_price_strips_vendor_prefix():
    assert price_for("z-ai/glm-5.2") == (1.19516, 4.18306)


@pytest.mark.parametrize("reverse", [False, True])
def test_price_uses_the_longest_matching_model_prefix(monkeypatch, reverse):
    from redcell_core.engine import pricing

    if reverse:
        monkeypatch.setattr(pricing, "PRICES", dict(reversed(pricing.PRICES.items())))

    assert price_for("gpt-5.4-mini-fast") == (0.75, 4.5)
    assert price_for("gpt-5.4-fast") == (2.5, 15.0)


def test_price_family_fallback_for_unknown_variant():
    assert price_for("glm-5.9") is not None


def test_estimate_cost_math():
    assert estimate_cost("claude-opus-5", 1_000_000, 1_000_000) == 30.0


def test_estimate_cost_is_zero_for_local_provider():
    assert estimate_cost("glm-4", 1_000_000, 1_000_000, provider="ollama") == 0.0


def test_estimate_cost_zero_for_unknown_model():
    assert estimate_cost("totally-unknown-9000", 1000, 1000) == 0.0


def test_usage_parses_dict():
    assert _usage({"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}) == (15, 10, 5)


def test_usage_total_is_derived_when_missing():
    total, _p, _c = _usage({"usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    assert total == 15


def test_usage_cost_extracted():
    assert _usage_cost({"usage": {"cost": 0.0123}}) == 0.0123


@pytest.mark.parametrize("resp,expected", [
    (None, (0, 0, 0)),
    ({}, (0, 0, 0)),
    ({"usage": {"total_tokens": 100, "prompt_tokens": 80}}, (100, 80, 20)),
    ({"usage": {"total_tokens": 100}}, (100, 0, 0)),
    ({"usage": {"prompt_tokens": None, "completion_tokens": "7"}}, (7, 0, 7)),
    (
        SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=3, completion_tokens=4, total_tokens=0)
        ),
        (7, 3, 4),
    ),
])
def test_usage_other_shapes(resp, expected):
    assert _usage(resp) == expected


def test_usage_cost_unparseable_is_zero():
    assert _usage_cost({"usage": {"cost": "x"}}) == 0.0
    assert _usage_cost({"usage": {"cost": None}}) == 0.0


def test_cost_prefers_openrouter_real_cost():
    client = LlmClient(LlmSettings(provider="openrouter", model="z-ai/glm-5.2"))
    resp = {"usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150, "cost": 0.0042}}
    assert client._cost(resp, 100, 50) == 0.0042


def test_cost_falls_back_to_table(monkeypatch):
    monkeypatch.setattr(litellm, "completion_cost", lambda **_: 0.0)
    client = LlmClient(LlmSettings(provider="custom", model="claude-opus-5"))
    resp = {"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0, "total_tokens": 1_000_000}}
    assert client._cost(resp, 1_000_000, 0) == 5.0


def test_cost_prefers_the_synced_provider_price(monkeypatch):
    from redcell_core.engine import pricing

    monkeypatch.setattr(litellm, "completion_cost", lambda **_: 0.0)
    monkeypatch.setitem(pricing.SYNCED, "anthropic", {"claude-opus-5": (5.0, 25.0)})
    client = LlmClient(LlmSettings(provider="anthropic", model="claude-opus-5"))
    resp = {"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0, "total_tokens": 1_000_000}}
    assert client._cost(resp, 1_000_000, 0) == 5.0


def test_openrouter_models_use_the_synced_openrouter_prices():
    from redcell_core.engine import pricing

    expected = pricing.SYNCED["openrouter"]["meta/muse-ember"]
    assert price_for("meta/muse-ember", "openrouter") == expected
    assert estimate_cost("meta/muse-ember", 1_000_000, 2_000_000, provider="openrouter") == pytest.approx(
        expected[0] + 2 * expected[1]
    )


def test_openrouter_models_use_nonzero_synced_prices(monkeypatch):
    from redcell_core.engine import pricing

    monkeypatch.setitem(
        pricing.SYNCED,
        "openrouter",
        {**pricing.SYNCED.get("openrouter", {}), "meta/muse-ember": (0.2, 0.9)},
    )
    assert price_for("meta/muse-ember", "openrouter") == (0.2, 0.9)
    assert estimate_cost("meta/muse-ember", 1_000_000, 2_000_000, provider="openrouter") == pytest.approx(2.0)


@pytest.mark.parametrize("model", ["gpt-oss-120b", "openai/gpt-oss-120b", "glm-5.9", "llama-4"])
def test_a_custom_endpoint_is_not_priced_by_model_family(model):
    assert price_for(model, "custom") is None
    assert estimate_cost(model, 1_000_000, 1_000_000, provider="custom") == 0.0


@pytest.mark.parametrize("model", ["claude-opus-5", "anthropic/claude-opus-5", "claude-opus-5-20260101"])
def test_a_custom_endpoint_keeps_the_price_of_a_listed_model(model):
    assert price_for(model, "custom") == (5.0, 25.0)
