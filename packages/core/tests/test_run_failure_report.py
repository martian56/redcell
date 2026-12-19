"""A run that fails on a model provider error says why in Chat and in Activity (issue #438)."""

import asyncio

import litellm
import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.execution import SimBackend
from redcell_core.engine.provider_errors import RAW_LIMIT
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.schemas import LlmSettings

FAKE_OR_KEY = "sk-or-" + "v1-" + "livekey" + "0123456789"

BLOCKED = (
    'OpenrouterException - {"error":{"message":"Provider returned error","code":403,"metadata":{"raw":'
    '"{\\"error\\":{\\"message\\":\\"Your access has been restricted due to repeated policy violations.\\",'
    '\\"type\\":\\"permission_error\\",\\"param\\":null,\\"code\\":\\"user_blocked\\"}}",'
    '"provider_name":"Google AI Studio","is_byok":false}},"user_id":"user_1"} '
    '{"error":{"message":"Provider returned error","code":502}} key ' + FAKE_OR_KEY
)


class BlockedLLM:
    cfg = LlmSettings(provider="openrouter", model="m", api_key=FAKE_OR_KEY)
    fallbacks: list = []

    async def complete(self, messages, tools=None, tool_choice="auto"):
        raise litellm.APIError(status_code=502, message=BLOCKED, llm_provider="openrouter", model="m")


class BrokenBackend(SimBackend):
    async def start(self, on_status=None):
        raise RuntimeError("docker is down")


async def _seed(name):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": name, "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Recon", "model": "m"})
    return ses.id, run.id


async def _cleanup(sid, rid):
    from redcell_core.models import Agent, AgentEdge, ChatMessage, Event
    from redcell_core.models import Run as _Run
    from redcell_core.models import Session as _Session
    from sqlalchemy import delete
    async with session_scope() as s:
        for m in (Agent, AgentEdge, ChatMessage, Event):
            await s.execute(delete(m).where(m.run_id == rid))
        await s.execute(delete(_Run).where(_Run.session_id == sid))
        await s.execute(delete(_Session).where(_Session.id == sid))


async def _run_live(rid, llm, backend):
    from redcell_core.config import settings as _s
    _s.checkpoint_enabled = False
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, rid)
    runner.llm = llm
    runner.backend = backend
    await asyncio.wait_for(runner.run(), timeout=30)


async def _engine_errors(rid):
    async with session_scope() as s:
        events = await events_repo.list_for_run(s, rid, source="orchestrator")
    return [e.text for e in events if e.text.startswith("engine error:")]


@pytest.mark.asyncio
async def test_provider_failure_posts_to_chat_and_reads_well_in_activity():
    sid, rid = await _seed("ProviderBlocked")
    try:
        await _run_live(rid, BlockedLLM(), SimBackend())
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
            chat = await chat_repo.list_for_run(s, rid)
        assert run.status == "failed"
        assert run.failure_reason.startswith("The model provider refused the request")
        assert FAKE_OR_KEY not in run.failure_reason
        assert [m.role for m in chat] == ["assistant"]
        assert chat[0].text == (
            "The run stopped because the model provider refused the request (Google AI Studio, HTTP 403). "
            "The provider said: Your access has been restricted due to repeated policy violations. "
            "Check the provider account or pick another model, then Resume."
        )
        [line] = await _engine_errors(rid)
        assert line.startswith("engine error: the model provider refused the request (permission refused, "
                               "Google AI Studio, HTTP 403). Your access has been restricted due to "
                               "repeated policy violations. Raw error: ")
        assert len(line.split("Raw error: ", 1)[1]) <= RAW_LIMIT + 3
        assert FAKE_OR_KEY not in line
        assert FAKE_OR_KEY[6:] not in line
    finally:
        await _cleanup(sid, rid)


@pytest.mark.asyncio
async def test_other_failures_keep_the_plain_engine_error_and_stay_out_of_chat():
    sid, rid = await _seed("BackendDown")
    try:
        await _run_live(rid, BlockedLLM(), BrokenBackend())
        async with session_scope() as s:
            chat = await chat_repo.list_for_run(s, rid)
            run = await runs_repo.get(s, rid)
        assert chat == []
        assert run.failure_reason == "execution backend unavailable: docker is down"
        assert await _engine_errors(rid) == ["engine error: execution backend unavailable: docker is down"]
    finally:
        await _cleanup(sid, rid)


class _Log:
    def __init__(self):
        self.records = []

    def _keep(self, msg, *args, **kwargs):
        self.records.append((msg % args if args else msg, kwargs))

    warning = exception = error = info = debug = _keep


@pytest.mark.asyncio
async def test_failed_chat_post_logs_a_redacted_line_without_the_exception_chain(monkeypatch):
    from redcell_core.engine import runner as runner_mod
    log = _Log()
    monkeypatch.setattr(runner_mod, "get_logger", lambda _name: log)

    async def broken_post(self, text):
        raise RuntimeError("chat store down while sending " + FAKE_OR_KEY)

    monkeypatch.setattr(LiveRunner, "_message_operator", broken_post)
    sid, rid = await _seed("ProviderBlockedChatDown")
    try:
        await _run_live(rid, BlockedLLM(), SimBackend())
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
        assert run.status == "failed"
        chat_lines = [(m, kw) for m, kw in log.records if "could not post the failure" in m]
        assert chat_lines
        for message, kwargs in chat_lines:
            assert not kwargs.get("exc_info")
            assert FAKE_OR_KEY not in message
            assert "RuntimeError" in message
    finally:
        await _cleanup(sid, rid)
