"""Unit tests for NoiseGovernor pacing and backoff behavior."""

from __future__ import annotations

import asyncio

import pytest
from redcell_core.engine import governor as gov_mod
from redcell_core.engine.governor import PROFILES, HostBucket, NoiseGovernor


def _patch_clock(monkeypatch, start: float = 100.0) -> list[float]:
    clock = [start]
    monkeypatch.setattr(gov_mod.time, "monotonic", lambda: clock[0])

    def make_bucket(*args, **kwargs):
        kwargs.setdefault("last_refill", clock[0])
        return HostBucket(*args, **kwargs)

    monkeypatch.setattr(gov_mod, "HostBucket", make_bucket)
    return clock


def test_unknown_profile_falls_back_to_balanced():
    gov = NoiseGovernor("nonexistent")
    assert gov.profile == "balanced"
    assert gov.base_delay == PROFILES["balanced"]["delay"]
    assert gov.burst == PROFILES["balanced"]["burst"]
    assert gov.backoff_factor == PROFILES["balanced"]["backoff_factor"]
    assert gov.max_delay == PROFILES["balanced"]["max_delay"]


def test_acquire_consumes_burst_then_waits_and_isolates_hosts(monkeypatch):
    clock = _patch_clock(monkeypatch)
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    gov = NoiseGovernor("quiet")
    assert asyncio.run(gov.acquire("a.example")) == 0.0
    assert asyncio.run(gov.acquire("b.example")) == 0.0
    waited = asyncio.run(gov.acquire("a.example"))
    assert waited == PROFILES["quiet"]["delay"]
    assert sleeps == [PROFILES["quiet"]["delay"]]


@pytest.mark.asyncio
async def test_concurrent_acquires_to_one_host_are_spread_out(monkeypatch):
    clock = _patch_clock(monkeypatch)
    real_sleep = asyncio.sleep
    sleepers: list[tuple[float, asyncio.Future]] = []

    async def fake_sleep(seconds: float) -> None:
        wake = asyncio.get_running_loop().create_future()
        sleepers.append((clock[0] + seconds, wake))
        await wake

    async def settle() -> None:
        for _ in range(20):
            await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    gov = NoiseGovernor("quiet")
    delay = PROFILES["quiet"]["delay"]
    done: list[float] = []

    async def go(host: str) -> float:
        waited = await gov.acquire(host)
        done.append(clock[0] - 100.0)
        return waited

    tasks = [asyncio.create_task(go("h")) for _ in range(5)]
    await settle()
    other = asyncio.create_task(gov.acquire("other"))
    await settle()
    assert other.done() and other.result() == 0.0
    assert [t.done() for t in tasks] == [True, False, False, False, False]

    while sleepers:
        sleepers.sort(key=lambda s: s[0])
        clock[0], wake = sleepers.pop(0)
        wake.set_result(None)
        await settle()

    expected = pytest.approx([n * delay for n in range(5)])
    assert [t.result() for t in tasks] == expected
    assert done == expected


def test_acquire_refills_tokens_over_time(monkeypatch):
    clock = _patch_clock(monkeypatch)
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    gov = NoiseGovernor("quiet")
    assert asyncio.run(gov.acquire("a.example")) == 0.0
    clock[0] += PROFILES["quiet"]["delay"]
    assert asyncio.run(gov.acquire("a.example")) == 0.0
    assert sleeps == []


def test_backoff_scales_delay_and_clamps_to_max_delay(monkeypatch):
    _patch_clock(monkeypatch)
    gov = NoiseGovernor("quiet")
    gov.backoff("missing.example")
    assert gov.stats() == {}

    asyncio.run(gov.acquire("a.example"))
    for _ in range(10):
        gov.backoff("a.example")
    stats = gov.stats()
    assert stats["a.example"]["delay"] == PROFILES["quiet"]["max_delay"]
    assert stats["a.example"]["tokens"] == pytest.approx(0.0)
