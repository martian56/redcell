"""Unit tests for NoiseGovernor pacing and backoff behavior."""

from __future__ import annotations

import asyncio
import time

import pytest
from redcell_core.engine import governor as gov_mod
from redcell_core.engine.governor import PROFILES, NoiseGovernor


def test_unknown_profile_falls_back_to_balanced():
    gov = NoiseGovernor("nonexistent")
    assert gov.profile == "balanced"
    assert gov.base_delay == PROFILES["balanced"]["delay"]
    assert gov.burst == PROFILES["balanced"]["burst"]
    assert gov.backoff_factor == PROFILES["balanced"]["backoff_factor"]
    assert gov.max_delay == PROFILES["balanced"]["max_delay"]


def test_acquire_consumes_burst_then_waits_and_isolates_hosts(monkeypatch):
    # HostBucket binds time.monotonic as default_factory at import time, so start at the real monotonic clock.
    clock = [time.monotonic() + 10.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(gov_mod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    gov = NoiseGovernor("quiet")
    assert asyncio.run(gov.acquire("a.example")) == 0.0
    assert asyncio.run(gov.acquire("b.example")) == 0.0
    waited = asyncio.run(gov.acquire("a.example"))
    assert waited == PROFILES["quiet"]["delay"]
    assert sleeps == [PROFILES["quiet"]["delay"]]


def test_acquire_refills_tokens_over_time(monkeypatch):
    clock = [time.monotonic() + 10.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(gov_mod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    gov = NoiseGovernor("quiet")
    assert asyncio.run(gov.acquire("a.example")) == 0.0
    clock[0] += PROFILES["quiet"]["delay"]
    assert asyncio.run(gov.acquire("a.example")) == 0.0
    assert sleeps == []


def test_backoff_scales_delay_and_clamps_to_max_delay(monkeypatch):
    now = time.monotonic() + 10.0
    monkeypatch.setattr(gov_mod.time, "monotonic", lambda: now)
    gov = NoiseGovernor("quiet")
    gov.backoff("missing.example")
    assert gov.stats() == {}

    asyncio.run(gov.acquire("a.example"))
    for _ in range(10):
        gov.backoff("a.example")
    stats = gov.stats()
    assert stats["a.example"]["delay"] == PROFILES["quiet"]["max_delay"]
    assert stats["a.example"]["tokens"] == pytest.approx(0.0)
