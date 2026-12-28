"""A model id the operator typed is accepted when it looks like one, listed in the catalog or not."""

import pytest
from redcell_core import model_caps, model_ids, model_info
from redcell_core.engine import pricing


@pytest.mark.parametrize("model", ["vendor/text-model", "text-model:free", "accounts/acme/models/text-1p5", "x" * 200])
def test_ordinary_ids_are_accepted(model):
    assert model_ids.problem(model) is None


@pytest.mark.parametrize("model", ["", "text model", " text-model", "text\nmodel", "text\x00model", "text\u200bmodel",
                                   "x" * 201])
def test_empty_long_and_unprintable_ids_are_refused(model):
    assert model_ids.problem(model)


def test_an_unlisted_model_is_described_as_unknown():
    row = model_info.describe("openrouter", "OpenRouter", "vendor/text-model")
    assert row["model"] == "vendor/text-model"
    assert all(row[k] is None for k in ("input_price", "output_price", "price_note", "context", "max_output",
                                        "input", "output"))
    caps = model_caps.caps("openrouter", "vendor/text-model")
    assert not caps.known and caps.takes("text") and caps.context is None
    assert pricing.exact_price("vendor/text-model", "openrouter") is None
    assert pricing.estimate_cost("vendor/text-model", 1000, 1000, "openrouter") == 0.0
