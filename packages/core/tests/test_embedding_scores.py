import json
import os
from pathlib import Path

import pytest
from redcell_core import local_embedder
from redcell_core.config import settings
from redcell_core.embedding_scores import DEFAULT_LIMITS, LOCAL_LABEL, LOCAL_LIMITS, label, limits

DATA = json.loads((Path(__file__).parent / "golden" / "embedding_pairs.json").read_text(encoding="utf-8"))
SCORES = DATA["local_scores"]


def _share(scores, limit):
    return sum(s >= limit for s in scores) / len(scores)


def test_the_local_duplicate_limit_never_joins_two_different_lessons():
    for group in ("near", "related", "unrelated"):
        assert _share(SCORES[group], LOCAL_LIMITS.duplicate) == 0
    assert _share(SCORES["same"], LOCAL_LIMITS.duplicate) >= 0.2


def test_the_local_relevance_limit_finds_most_lessons_and_no_off_topic_ones():
    assert _share(SCORES["relevant"], LOCAL_LIMITS.relevant) >= 0.8
    assert _share(SCORES["irrelevant"], LOCAL_LIMITS.relevant) <= 0.07
    assert _share(SCORES["off_topic"], LOCAL_LIMITS.relevant) == 0


@pytest.mark.parametrize("model", [LOCAL_LABEL, DATA["run_pair_model"]])
def test_lessons_from_two_real_runs_join_only_the_repeated_one(model):
    limit = limits(model).duplicate
    for pair, local in zip(DATA["run_pairs"], SCORES["run_pairs"], strict=True):
        score = local if model == LOCAL_LABEL else pair["score"]
        assert (score >= limit) is pair["duplicate"]


def test_limits_belong_to_the_model():
    assert limits(LOCAL_LABEL) == LOCAL_LIMITS
    assert limits("openai/text-embedding-3-small").duplicate == 0.85
    assert limits("acme/unheard-of") == DEFAULT_LIMITS
    assert limits("intfloat/e5-large-v2").relevant > DEFAULT_LIMITS.relevant


def test_the_same_model_has_one_label_whichever_way_it_is_called():
    assert label("openai", "text-embedding-3-small") == label("openrouter", "openai/text-embedding-3-small")


@pytest.mark.skipif(not os.environ.get("REDCELL_TEST_REAL_EMBEDDER"), reason="set REDCELL_TEST_REAL_EMBEDDER to run")
async def test_the_real_model_agrees_with_the_recorded_scores(monkeypatch, real_embed_cache):
    monkeypatch.setattr(settings, "embed_cache", real_embed_cache)
    monkeypatch.setattr(settings, "embed_offline", False)
    embedder = local_embedder.LocalEmbedder()

    async def scores(pairs):
        first = await embedder.embed([a for a, _ in pairs])
        second = await embedder.embed([b for _, b in pairs])
        assert {len(v) for v in first + second} == {384}
        return [sum(x * y for x, y in zip(a, b, strict=True)) for a, b in zip(first, second, strict=True)]

    same, unrelated = await scores(DATA["same"]), await scores(DATA["unrelated"])
    assert min(same) > max(unrelated)
    assert same == pytest.approx(SCORES["same"], abs=0.03)
    lessons = [text for _, text in DATA["run_lessons"]]
    runs = await scores([(lessons[p["lessons"][0]], lessons[p["lessons"][1]]) for p in DATA["run_pairs"]])
    assert [s >= LOCAL_LIMITS.duplicate for s in runs] == [p["duplicate"] for p in DATA["run_pairs"]]
