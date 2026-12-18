"""Integration tests for the orchestrator plan/act loop control flow (issue #314).

These drive the LangGraph nodes directly with stubbed dispatch/gate/stop/LLM so
the loop's branching and the untrusted-output framing are exercised without a
live backend or model.
"""

import pytest

from redcell_core.engine.runner import MAX_ORCH_STEPS, LiveRunner


def _runner() -> LiveRunner:
    return LiveRunner(object(), "run-loop")


@pytest.mark.asyncio
async def test_act_without_tool_calls_nudges_toward_a_tool():
    r = _runner()
    out = await r._act({"messages": [], "pending": {"content": "hm", "tool_calls": []}})
    last = out["messages"][-1]
    assert last["role"] == "user" and "Use a tool" in last["content"]
    assert not out.get("done")


@pytest.mark.asyncio
async def test_act_finish_tool_sets_done(monkeypatch):
    r = _runner()

    async def fake_dispatch(name, args):
        return {"ok": True}

    monkeypatch.setattr(r, "_dispatch", fake_dispatch)
    out = await r._act({"messages": [], "pending": {"tool_calls": [
        {"id": "c1", "name": "finish", "arguments": "{}"},
    ]}})
    assert out["done"] is True
    assert out["messages"][-1]["role"] == "tool"


@pytest.mark.asyncio
async def test_act_frames_untrusted_tool_result(monkeypatch):
    r = _runner()

    async def fake_dispatch(name, args):
        return {"output": "root:x:0:0:root"}

    monkeypatch.setattr(r, "_dispatch", fake_dispatch)
    out = await r._act({"messages": [], "pending": {"tool_calls": [
        {"id": "c1", "name": "shell_exec", "arguments": "{}"},
    ]}})
    content = out["messages"][-1]["content"]
    assert content.startswith(f"[REDCELL:UNTRUSTED {r._nonce}]")
    assert "root:x:0:0" in content


@pytest.mark.asyncio
async def test_act_internal_tool_result_is_not_framed(monkeypatch):
    r = _runner()

    async def fake_dispatch(name, args):
        return {"recorded": True}

    monkeypatch.setattr(r, "_dispatch", fake_dispatch)
    out = await r._act({"messages": [], "pending": {"tool_calls": [
        {"id": "c1", "name": "record_finding", "arguments": "{}"},
    ]}})
    assert "REDCELL:UNTRUSTED" not in out["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_plan_stops_when_the_run_is_stopped(monkeypatch):
    r = _runner()

    async def noop():
        return None

    async def stopped():
        return True

    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", stopped)
    out = await r._plan({"messages": [], "steps": 0})
    assert out["done"] is True


@pytest.mark.asyncio
async def test_plan_stops_at_the_step_budget(monkeypatch):
    r = _runner()

    async def noop():
        return None

    async def not_stopped():
        return False

    async def fake_event(source, typ, text):
        return None

    monkeypatch.setattr(r, "_gate", noop)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    monkeypatch.setattr(r, "_event", fake_event)
    out = await r._plan({"messages": [], "steps": MAX_ORCH_STEPS})
    assert out["done"] is True
