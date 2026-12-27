"""Executor model rotation within a run (issue #308)."""

from __future__ import annotations

import asyncio

import pytest
from redcell_core.engine.llm import LlmClient
from redcell_core.engine.pricing import estimate_cost
from redcell_core.engine.run.executor import _executor_llm
from redcell_core.engine.runner import LiveRunner
from redcell_core.schemas import LlmSettings


@pytest.fixture
def calls(monkeypatch):
    seen: list[str] = []
    down: set[str] = set()

    async def once(self, messages, tools=None, tool_choice="auto"):
        seen.append(self.cfg.model)
        if self.cfg.model in down:
            raise RuntimeError(f"{self.cfg.model} is down")
        return {"role": "assistant", "content": self.cfg.model}

    monkeypatch.setattr(LlmClient, "_complete_once", once)
    return seen, down


def _pool(*models: str) -> LlmClient:
    primary, *rest = [LlmClient(LlmSettings(provider="openrouter", model=m)) for m in models]
    primary.fallbacks = rest
    return primary


def _runner(llm: LlmClient, rotation: str = "executors") -> LiveRunner:
    r = LiveRunner(object(), "run-rotate")
    r.llm = llm
    r._llm_rotation = rotation
    return r


async def _launch_and_collect(r: LiveRunner, monkeypatch, count: int) -> tuple[list[str], list[dict]]:
    events: list[str] = []
    launches: list[dict] = []

    async def fake_event(source, typ, text):
        events.append(text)

    async def noop(*a, **k):
        return None

    async def not_stopped():
        return False

    async def nothing():
        return ""

    monkeypatch.setattr(r, "_event", fake_event)
    monkeypatch.setattr(r, "_book_usage", noop)
    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_available_tools", nothing)
    monkeypatch.setattr(r, "_delegate_context", nothing)
    monkeypatch.setattr(r, "_select_playbooks", lambda objective, forced: ([], []))
    for i in range(count):
        launches.append(r._launch_executor(f"exec{i}", "probe"))
        await asyncio.gather(*list(r._executor_tasks))
    answered = [rep["report"]["summary"] for rep in r._drain_reports()]
    r._rotation_events = events
    return answered, launches


@pytest.mark.asyncio
async def test_executors_rotate_round_robin_from_the_primary(calls, monkeypatch):
    r = _runner(_pool("a", "b", "c"))
    answered, launches = await _launch_and_collect(r, monkeypatch, 5)
    assert answered == ["a", "b", "c", "a", "b"]
    assert [x.get("model") for x in launches] == [None, "openrouter/b", "openrouter/c", None, "openrouter/b"]
    assert r._rotation_events.count("model rotation: using openrouter/b") == 2
    assert "model rotation: using openrouter/a" not in r._rotation_events


@pytest.mark.asyncio
async def test_orchestrator_stays_on_the_primary(calls, monkeypatch):
    r = _runner(_pool("a", "b", "c"))
    await _launch_and_collect(r, monkeypatch, 2)
    out = await r._complete([], [])
    assert out["content"] == "a"
    assert _executor_llm.get() is None


@pytest.mark.asyncio
async def test_rotated_executor_fails_over_after_its_own_position_and_wraps(calls):
    seen, down = calls
    primary = _pool("a", "b", "c", "d")
    rotated = primary.rotate_to(2)
    assert rotated.cfg.model == "c"
    assert [fb.cfg.model for fb in rotated.fallbacks] == ["d", "a", "b"]
    down.update({"c", "d"})
    out = await rotated.complete([])
    assert out["content"] == "a"
    assert seen == ["c", "d", "a"]
    assert out["failover"]["model"] == "a"
    assert primary._active == 0


def test_rotate_to_position_zero_is_the_primary_itself():
    primary = _pool("a", "b")
    assert primary.rotate_to(0) is primary
    assert primary.rotate_to(2) is primary


@pytest.mark.asyncio
async def test_rotation_prices_with_the_model_that_answered(monkeypatch):
    import litellm

    def fake_cost(**kwargs):
        raise ValueError("unpriced")

    async def fake_acompletion(model, messages, **kwargs):
        if model.endswith("deepseek-v4-pro"):
            raise RuntimeError("down")
        return {"choices": [{"message": {"content": model}}],
                "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000, "total_tokens": 2_000_000}}

    monkeypatch.setattr(litellm, "completion_cost", fake_cost)
    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    primary = LlmClient(LlmSettings(provider="moonshot", model="kimi-k3", api_key="k1"), fallbacks=[
        LlmClient(LlmSettings(provider="deepseek", model="deepseek-v4-pro", api_key="k2")),
        LlmClient(LlmSettings(provider="xai", model="gpt-5.6", api_key="k3")),
    ])
    r = _runner(primary)
    booked: list[dict] = []
    events: list[str] = []

    async def capture(out, source):
        booked.append(out)

    async def fake_event(source, typ, text):
        events.append(text)

    monkeypatch.setattr(r, "_book_usage", capture)
    monkeypatch.setattr(r, "_event", fake_event)
    token = _executor_llm.set(primary.rotate_to(1))
    try:
        out = await r._complete([], [], source="exec1")
    finally:
        _executor_llm.reset(token)
    assert out["failover"]["model"] == "gpt-5.6"
    expected = estimate_cost("gpt-5.6", 1_000_000, 1_000_000, "xai")
    assert expected and booked[0]["cost"] == expected
    assert expected != estimate_cost("kimi-k3", 1_000_000, 1_000_000, "moonshot")
    assert booked[0]["usage_tokens"] == 2_000_000
    assert events == ["model failover: now using xai/gpt-5.6 (deepseek/deepseek-v4-pro failed: down)"]


@pytest.mark.asyncio
async def test_rotation_off_keeps_every_executor_on_the_primary(calls, monkeypatch):
    r = _runner(_pool("a", "b", "c"), rotation="off")
    answered, launches = await _launch_and_collect(r, monkeypatch, 3)
    assert answered == ["a", "a", "a"]
    assert all("model" not in x for x in launches)
    assert not any(e.startswith("model rotation") for e in r._rotation_events)


@pytest.mark.asyncio
async def test_rotation_without_fallbacks_keeps_the_primary(calls, monkeypatch):
    r = _runner(_pool("a"))
    answered, _ = await _launch_and_collect(r, monkeypatch, 2)
    assert answered == ["a", "a"]
    assert r._executor_slot == 0


def test_rotation_setting_defaults_off_and_validates():
    assert LlmSettings().rotation == "off"
    assert LlmSettings(**{"provider": "x", "model": "y"}).rotation == "off"
    assert LlmSettings(rotation="executors").rotation == "executors"
    with pytest.raises(ValueError):
        LlmSettings(rotation="random")
