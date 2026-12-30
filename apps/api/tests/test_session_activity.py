import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import ChatMessage, Event, Finding, Run
from redcell_core.repositories import sessions as sessions_repo

START = "2026-11-01T00:00:00+00:00"
EVENT = "2026-11-02T00:00:00+00:00"
MESSAGE = "2026-11-03T00:00:00+00:00"


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _add(*rows):
    async with session_scope() as s:
        for row in rows:
            s.add(row)


async def _session() -> tuple[str, str]:
    async with session_scope() as s:
        row = await sessions_repo.create(s, {"name": "activity", "client": "QA", "status": "active"})
        row.created_at = "2026-10-01T00:00:00+00:00"
        return row.id, row.created_at


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app, base_url="http://testserver/api/v1/") as c:
        assert c.post("auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


def _seen(client, sid):
    one = client.get(f"sessions/{sid}").json()
    assert next(x for x in client.get("sessions").json() if x["id"] == sid) == one
    return one


def test_last_active_follows_runs_events_and_messages(client):
    sid, created = client.portal.call(_session)
    run_id = f"run-{sid}"
    assert _seen(client, sid)["lastActiveAt"] == created
    client.portal.call(_add, Run(id=run_id, session_id=sid, name="r", status="completed", model="m", started_at=START),
                       Run(id=f"{run_id}-b", session_id=sid, name="r", status="stopped", model="m", started_at=created))
    assert _seen(client, sid)["lastActiveAt"] == START
    client.portal.call(_add, Event(id=f"ev-{sid}", run_id=run_id, source="x", type="net", text="", ts=EVENT))
    assert _seen(client, sid)["lastActiveAt"] == EVENT
    client.portal.call(_add, ChatMessage(id=f"msg-{sid}", run_id=run_id, role="operator", text="hi", ts=MESSAGE))
    assert _seen(client, sid)["lastActiveAt"] == MESSAGE


def test_only_dismissed_findings_are_left_out_of_the_counts(client):
    sid, created = client.portal.call(_session)
    client.portal.call(_add, *[
        Finding(id=f"f-{sid}-{status}", session_id=sid, title=status, severity="high", cvss=7.5, location="/",
                status=status, created_at=created)
        for status in ("candidate", "verified", "inconclusive", "fixed", "accepted_risk", "dismissed")])
    seen = _seen(client, sid)
    assert seen["findingsCount"] == 5
    assert seen["severityCounts"]["high"] == 5
