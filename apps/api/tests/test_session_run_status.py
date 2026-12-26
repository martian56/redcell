import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _seed(runs: list[tuple[str, str]]) -> str:
    async with session_scope() as s:
        sid = (await sessions_repo.create(s, {"name": "state", "client": "QA", "status": "active"})).id
        for day, (status, kind) in enumerate(runs, start=1):
            await runs_repo.create(s, {"session_id": sid, "name": "r", "status": status, "kind": kind, "model": "m",
                                       "started_at": f"2026-11-{day:02}T00:00:00+00:00"})
        return sid


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app, base_url="http://testserver/api/v1/") as c:
        assert c.post("auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


def test_run_status_is_the_live_run_or_the_newest_one(client):
    run = "engagement"
    cases = [
        ([], None),
        ([("planning", "planning")], None),
        ([("failed", run), ("completed", run)], "completed"),
        ([("completed", run), ("stopped", run)], "stopped"),
        ([("paused", run), ("completed", run)], "paused"),
        ([("queued", run), ("paused", run), ("completed", run)], "queued"),
        ([("running", run), ("queued", run)], "running"),
    ]
    made = [(client.portal.call(_seed, runs), want) for runs, want in cases]
    try:
        listed = {x["id"]: x["runStatus"] for x in client.get("sessions").json()}
        for sid, want in made:
            assert client.get(f"sessions/{sid}").json()["runStatus"] == want
            assert listed[sid] == want
    finally:
        for sid, _ in made:
            client.delete(f"sessions/{sid}")
