import asyncio
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

from redcell_core.db import session_scope
from redcell_core.engine.run import context
from redcell_core.repositories import memory as memory_repo


def test_engagement_memory_saves_each_severity_once(monkeypatch):
    saved = {}
    findings = [SimpleNamespace(title=f"finding {i}", severity=severity)
                for i, severity in enumerate(["critical", "high", "info", "info", "high"])]

    @asynccontextmanager
    async def scope():
        yield None

    async def list_findings(*args, **kwargs):
        return findings

    async def list_nothing(*args, **kwargs):
        return []

    async def create_memory(s, data):
        saved.update(data)

    async def embed(text):
        return None

    monkeypatch.setattr(context, "session_scope", scope)
    monkeypatch.setattr(context.findings_repo, "list_for_session", list_findings)
    monkeypatch.setattr(context.hosts_repo, "list_for_session", list_nothing)
    monkeypatch.setattr(context.events_repo, "list_for_run", list_nothing)
    monkeypatch.setattr(context.memory_repo, "create_memory", create_memory)
    run = SimpleNamespace(session_id="ses-1", run_id="run-1", run_name="Run", instruction="", brief="",
                          kind="general", scope=[], _embed=embed,
                          _objective_state=lambda: SimpleNamespace(text=""))

    asyncio.run(context.ContextMixin._capture_engagement_memory(run))

    assert saved["tags"] == ["critical", "high", "info"]


async def test_keyword_search_matches_tags_whatever_their_case():
    word = f"zq{uuid.uuid4().hex[:8]}"
    async with session_scope() as s:
        row = await memory_repo.create_knowledge(s, {"content": "unrelated text", "tags": [word.upper(), "Windows"]})
        kid = row.id
    try:
        async with session_scope() as s:
            assert [r.id for r in await memory_repo.match_knowledge(s, f"{word} login")] == [kid]
            assert [r.id for r in await memory_repo.match_knowledge(s, f"{word} windows")] == [kid]
    finally:
        async with session_scope() as s:
            await memory_repo.delete_knowledge(s, kid)


def test_engagement_memory_excludes_dismissed_findings(monkeypatch):
    saved = {}
    findings = [
        SimpleNamespace(title="Real SQLi", severity="high", status="confirmed"),
        SimpleNamespace(title="False positive", severity="critical", status="dismissed"),
    ]

    @asynccontextmanager
    async def scope():
        yield None

    async def list_findings(*args, **kwargs):
        return findings

    async def list_nothing(*args, **kwargs):
        return []

    async def create_memory(s, data):
        saved.update(data)

    async def embed(text):
        return None

    monkeypatch.setattr(context, "session_scope", scope)
    monkeypatch.setattr(context.findings_repo, "list_for_session", list_findings)
    monkeypatch.setattr(context.hosts_repo, "list_for_session", list_nothing)
    monkeypatch.setattr(context.events_repo, "list_for_run", list_nothing)
    monkeypatch.setattr(context.memory_repo, "create_memory", create_memory)
    run = SimpleNamespace(session_id="ses-1", run_id="run-1", run_name="Run", instruction="", brief="",
                          kind="general", scope=[], _embed=embed,
                          _objective_state=lambda: SimpleNamespace(text=""))

    asyncio.run(context.ContextMixin._capture_engagement_memory(run))

    assert "Findings (1): Real SQLi (high)" in saved["summary"]
    assert "False positive" not in saved["summary"]
    assert saved["tags"] == ["high"]


def test_engagement_memory_omits_findings_when_all_dismissed(monkeypatch):
    saved = {}
    findings = [
        SimpleNamespace(title="False positive", severity="critical", status="dismissed"),
    ]

    @asynccontextmanager
    async def scope():
        yield None

    async def list_findings(*args, **kwargs):
        return findings

    async def list_nothing(*args, **kwargs):
        return []

    async def create_memory(s, data):
        saved.update(data)

    async def embed(text):
        return None

    monkeypatch.setattr(context, "session_scope", scope)
    monkeypatch.setattr(context.findings_repo, "list_for_session", list_findings)
    monkeypatch.setattr(context.hosts_repo, "list_for_session", list_nothing)
    monkeypatch.setattr(context.events_repo, "list_for_run", list_nothing)
    monkeypatch.setattr(context.memory_repo, "create_memory", create_memory)
    run = SimpleNamespace(session_id="ses-1", run_id="run-1", run_name="Run", instruction="", brief="",
                          kind="general", scope=[], _embed=embed,
                          _objective_state=lambda: SimpleNamespace(text=""))

    asyncio.run(context.ContextMixin._capture_engagement_memory(run))

    assert "Findings (" not in saved["summary"]
    assert "False positive" not in saved["summary"]
    assert saved["tags"] == []
