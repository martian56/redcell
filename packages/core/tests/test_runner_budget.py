"""Enforcing a run's token budget so autonomous spend stops (issue #292)."""

import pytest
from redcell_core.engine.runner import LiveRunner


def _runner() -> LiveRunner:
    return LiveRunner(object(), "run-test")


def test_zero_budget_means_unlimited():
    r = _runner()
    r.budget_tokens = 0
    assert r._over_budget(10_000_000) is False


def test_over_budget_only_at_or_past_the_cap():
    r = _runner()
    r.budget_tokens = 1000
    assert r._over_budget(999) is False
    assert r._over_budget(1000) is True
    assert r._over_budget(1500) is True


@pytest.mark.asyncio
async def test_budget_exhaustion_stops_the_loops_without_a_db_round_trip():
    r = _runner()
    r._budget_exhausted = True
    assert await r._stopped() is True
