import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from redcell_core.engine.run import context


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
