"""Ordered model failover inside a run (issue #308)."""

import pytest
from redcell_core.engine import llm as llm_mod
from redcell_core.engine.llm import LlmClient
from redcell_core.schemas import LlmSettings


def _client(name: str, fail: bool = False) -> LlmClient:
    c = LlmClient(LlmSettings(provider="openrouter", model=name))
    c.calls = 0

    async def once(messages, tools=None, tool_choice="auto"):
        c.calls += 1
        if c.fail:
            raise RuntimeError(f"{name} is down")
        return {"role": "assistant", "content": name}

    c.fail = fail
    c._complete_once = once
    return c


def _chain(*clients: LlmClient) -> LlmClient:
    primary = clients[0]
    primary.fallbacks = list(clients[1:])
    return primary


@pytest.mark.asyncio
async def test_primary_answers_without_touching_fallbacks():
    a, b = _client("a"), _client("b")
    out = await _chain(a, b).complete([])
    assert out["content"] == "a" and "failover" not in out
    assert b.calls == 0


@pytest.mark.asyncio
async def test_fails_over_in_order_and_reports_it():
    a, b, c = _client("a", fail=True), _client("b", fail=True), _client("c")
    out = await _chain(a, b, c).complete([])
    assert out["content"] == "c"
    assert out["failover"]["model"] == "c"
    assert "a is down" in out["failover"]["error"]


@pytest.mark.asyncio
async def test_fallback_stays_active_during_the_cooldown():
    a, b = _client("a", fail=True), _client("b")
    chain = _chain(a, b)
    await chain.complete([])
    a.fail = False
    out = await chain.complete([])
    assert out["content"] == "b"
    assert a.calls == 1


@pytest.mark.asyncio
async def test_primary_is_retried_after_the_cooldown(monkeypatch):
    a, b = _client("a", fail=True), _client("b")
    chain = _chain(a, b)
    await chain.complete([])
    a.fail = False
    monkeypatch.setattr(llm_mod.time, "monotonic", lambda: chain._retry_primary_at + 1)
    out = await chain.complete([])
    assert out["content"] == "a"


@pytest.mark.asyncio
async def test_raises_the_last_error_when_every_model_fails():
    a, b = _client("a", fail=True), _client("b", fail=True)
    with pytest.raises(RuntimeError, match="b is down"):
        await _chain(a, b).complete([])


def test_settings_accept_a_fallback_list():
    s = LlmSettings(provider="openrouter", model="x", fallbacks=[{"provider": "deepseek", "model": "y"}])
    assert s.fallbacks[0].provider == "deepseek"
    assert LlmSettings().fallbacks == []


@pytest.mark.asyncio
async def test_a_context_refusal_names_the_model_that_refused():
    a, b = _client("a", fail=True), _client("b")
    chain = _chain(a, b)
    chain.raise_overflow = True

    async def refuse(messages, tools=None, tool_choice="auto"):
        raise RuntimeError("This model's maximum context length is 16000 tokens.")

    b._complete_once = refuse
    with pytest.raises(RuntimeError) as caught:
        await chain.complete([])
    assert llm_mod.refused_by(caught.value) == ("openrouter", "b")
