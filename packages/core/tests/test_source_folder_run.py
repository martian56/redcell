"""The engine refuses a host folder at mount time, whatever the session row says."""

import pytest
from redcell_core.db import session_scope
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


class _Bus:
    async def publish_json(self, channel, payload):
        return None


class _Backend:
    name = "fake"

    def __init__(self):
        self.started = False

    async def start(self, on_status=None):
        self.started = True

    async def close(self):
        return None


async def _run(source: str) -> str:
    async with session_scope() as s:
        session = await sessions_repo.create(s, {"name": "Review", "client": "C", "kind": "code", "source": source,
                                                 "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": session.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3"})
    return run.id


@pytest.mark.parametrize(("source", "mounts"), [("/", None), ("/srv/app", ["/srv/app:/src:ro"])])
async def test_mounts_follow_the_source_check(monkeypatch, source, mounts):
    seen = {}
    monkeypatch.setattr(runner_mod, "build_backend", lambda *a, **k: seen.update(k) or _Backend())
    r = LiveRunner(_Bus(), await _run(source))
    await r._load()
    assert seen["mounts"] == mounts
    assert (r._source_refused is not None) is (mounts is None)


async def test_a_run_with_a_host_folder_fails_before_the_container_starts(monkeypatch):
    backend = _Backend()
    monkeypatch.setattr(runner_mod, "build_backend", lambda *a, **k: backend)
    rid = await _run("/")
    await LiveRunner(_Bus(), rid).run()
    assert backend.started is False
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
    assert run.status == "failed" and "refused" in run.failure_reason
