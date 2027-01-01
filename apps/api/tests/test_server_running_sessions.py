import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import runs as runs_repo

BASE = {"name": "S", "client": "C", "scope": ["10.0.0.0/24"], "targets": ["10.0.0.5"]}


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _add_run(sid: str, status: str) -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "r", "status": status, "model": "m",
                                         "started_at": "2026-11-01T00:00:00+00:00"})
        return run.id


async def _set_status(rid: str, status: str) -> None:
    async with session_scope() as s:
        await runs_repo.set_status(s, rid, status)


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app, base_url="http://testserver/api/v1/") as c:
        assert c.post("auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


@pytest.fixture
def server(client):
    made = []

    def make(name: str) -> str:
        r = client.post("servers", json={"name": name, "host": "10.1.2.3", "username": "root",
                                         "authMethod": "password", "password": "x"})
        assert r.status_code == 200, r.text
        made.append(r.json()["id"])
        return made[-1]

    yield make
    for sid in made:
        client.delete(f"servers/{sid}")


@pytest.fixture
def session(client, server):
    made = []

    def make(**extra) -> str:
        r = client.post("sessions", json={**BASE, **extra})
        assert r.status_code == 200, r.text
        made.append(r.json()["id"])
        return made[-1]

    yield make
    for sid in made:
        for run in client.get(f"sessions/{sid}/runs").json():
            client.portal.call(_set_status, run["id"], "stopped")
        assert client.delete(f"sessions/{sid}").status_code == 204


def _counts(client, *server_ids: str) -> list[int]:
    listed = {x["id"]: x["runningSessions"] for x in client.get("servers").json()}
    counts = [client.get(f"servers/{i}").json()["runningSessions"] for i in server_ids]
    assert [listed[i] for i in server_ids] == counts
    return counts


@pytest.mark.parametrize("status", ["queued", "running", "paused"])
def test_a_server_counts_a_session_only_while_its_run_is_live(client, server, session, status):
    sid = server("exec")
    ses = session(serverId=sid)
    assert _counts(client, sid) == [0]
    run = client.portal.call(_add_run, ses, status)
    assert _counts(client, sid) == [1]
    assert client.patch(f"servers/{sid}", json={"region": "eu"}).json()["runningSessions"] == 1
    client.portal.call(_set_status, run, "completed")
    assert _counts(client, sid) == [0]


def test_a_session_counts_once_for_every_server_it_uses(client, server, session):
    execution, pivot, unused = server("exec"), server("pivot"), server("unused")
    ses = session(serverId=execution, servers=[{"serverId": pivot, "role": "pivot"},
                                               {"serverId": execution, "role": "pivot"}])
    other = session(serverId=execution)
    session(serverId=pivot)
    client.portal.call(_add_run, ses, "running")
    client.portal.call(_add_run, ses, "queued")
    client.portal.call(_add_run, other, "running")
    assert _counts(client, execution, pivot, unused) == [2, 1, 0]
