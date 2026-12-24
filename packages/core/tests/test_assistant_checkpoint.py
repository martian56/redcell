"""answer_run contextualizes the chat from the orchestrator's saved checkpoint
conversation, and the pure rendering helper drops system messages, caps length,
truncates tool results, and neutralizes untrusted markers."""

import asyncio

from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.engine import assistant
from redcell_core.engine.assistant import _render_conversation
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


def test_render_conversation_drops_system_and_strips_markers():
    msgs = [
        {"role": "system", "content": "SECRET SYSTEM PROMPT"},
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "working",
         "tool_calls": [{"function": {"name": "delegate"}}]},
        {"role": "tool", "name": "nmap_scan",
         "content": "[REDCELL:UNTRUSTED n]\n" + "p" * 1000 + "\n[REDCELL:/UNTRUSTED n]"},
    ]
    out = _render_conversation(msgs, tool_cap=50)
    assert "SECRET SYSTEM PROMPT" not in out
    assert "REDCELL" not in out
    assert "working" in out and "delegate" in out
    assert "p" * 50 in out and "p" * 51 not in out


def test_render_conversation_caps_total_and_keeps_tail():
    msgs = [{"role": "user", "content": f"msg{i} " + "x" * 100} for i in range(60)]
    out = _render_conversation(msgs, max_messages=40, char_cap=500)
    assert len(out) <= 500
    assert "msg59" in out
    assert "msg0 " not in out


def test_answer_run_builds_prompt_from_checkpoint(monkeypatch):
    captured = {}

    class FakeLlm:
        def __init__(self, *a, **k):
            pass

        async def complete(self, messages, tools=None, tool_choice="auto"):
            captured["messages"] = messages
            return {"role": "assistant",
                    "content": "I compromised the box and read /etc/shadow."}

    async def fake_ckpt(run_id):
        return [
            {"role": "system", "content": "SECRET SYSTEM PROMPT"},
            {"role": "user", "content": "Begin the engagement."},
            {"role": "assistant", "content": "Scanning now.",
             "tool_calls": [{"id": "c1", "function": {"name": "delegate", "arguments": "{}"}}]},
            {"role": "tool", "name": "shell_exec",
             "content": "[REDCELL:UNTRUSTED abc]\nuid=0(root)\n[REDCELL:/UNTRUSTED abc]"},
        ]

    async def fake_secret(s, provider):
        return ("test-key", None)

    monkeypatch.setattr(assistant, "LlmClient", FakeLlm)
    monkeypatch.setattr(assistant, "_load_checkpoint_messages", fake_ckpt)
    monkeypatch.setattr(assistant.creds_repo, "get_secret", fake_secret)

    async def body():
        await seed.bootstrap()
        async with session_scope() as s:
            ses = await sessions_repo.create(s, {"name": "CkptT", "client": "QA",
                                                 "scope": ["*.t"], "targets": ["https://t"],
                                                 "status": "active"})
            run = await runs_repo.create(s, {"session_id": ses.id, "name": "r",
                                             "status": "completed", "model": "kimi-k3"})
            rid = run.id
        out = await assistant.answer_run(rid, "what did you achieve?")
        await engine.dispose()
        return out

    out = asyncio.run(body())
    assert out["kind"] == "reply"
    system = captured["messages"][0]["content"]
    assert "orchestrator of this engagement" in system
    assert "Scanning now." in system
    assert "uid=0(root)" in system
    assert "SECRET SYSTEM PROMPT" not in system
    assert "REDCELL:UNTRUSTED" not in system


def test_answer_run_falls_back_without_checkpoint(monkeypatch):
    captured = {}

    class FakeLlm:
        def __init__(self, *a, **k):
            pass

        async def complete(self, messages, tools=None, tool_choice="auto"):
            captured["messages"] = messages
            return {"role": "assistant", "content": "No checkpoint available."}

    async def fake_ckpt(run_id):
        return None

    async def fake_secret(s, provider):
        return ("test-key", None)

    monkeypatch.setattr(assistant, "LlmClient", FakeLlm)
    monkeypatch.setattr(assistant, "_load_checkpoint_messages", fake_ckpt)
    monkeypatch.setattr(assistant.creds_repo, "get_secret", fake_secret)

    async def body():
        await seed.bootstrap()
        async with session_scope() as s:
            ses = await sessions_repo.create(s, {"name": "CkptT2", "client": "QA",
                                                 "scope": ["*.t"], "targets": ["https://t"],
                                                 "status": "active"})
            run = await runs_repo.create(s, {"session_id": ses.id, "name": "r",
                                             "status": "completed", "model": "kimi-k3"})
            rid = run.id
        out = await assistant.answer_run(rid, "status?")
        await engine.dispose()
        return out

    out = asyncio.run(body())
    assert out["kind"] == "reply"
    system = captured["messages"][0]["content"]
    assert "REDCELL run assistant" in system


async def test_a_chat_answer_without_usage_is_booked_as_an_estimate(monkeypatch):
    class Silent:
        def __init__(self, *args, **kwargs):
            pass

        async def complete(self, messages, tools=None, tool_choice="auto"):
            return {"role": "assistant", "content": "We read the config file.", "usage_tokens": 0}

    async def key(s, provider):
        return "test-key", None

    monkeypatch.setattr(assistant, "LlmClient", Silent)
    monkeypatch.setattr(assistant.creds_repo, "get_secret", key)
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Usage", "client": "QA", "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "completed", "model": "kimi-k3",
                                         "provider": "moonshot"})
        rid = run.id
    await assistant.answer_run(rid, "status?")
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        assert run.input_tokens > 100 and run.output_tokens > 0
        assert run.tokens == run.input_tokens + run.output_tokens and run.cost_usd > 0
