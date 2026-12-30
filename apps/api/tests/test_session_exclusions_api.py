import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine

BASE = {"name": "Exclusions", "client": "Acme", "scope": ["*.example.com"], "targets": ["https://app.example.com"]}


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


def test_exclusions_are_saved_and_kept_when_not_sent(client):
    sid = client.post("/api/v1/sessions", json={**BASE, "exclusions": [" admin.example.com:8443 ", ""]}).json()["id"]
    assert client.get(f"/api/v1/sessions/{sid}").json()["exclusions"] == ["admin.example.com:8443"]
    assert client.patch(f"/api/v1/sessions/{sid}", json={"name": "Renamed"}).status_code == 200
    assert client.patch(f"/api/v1/sessions/{sid}", json={"exclusions": None}).status_code == 200
    assert client.get(f"/api/v1/sessions/{sid}").json()["exclusions"] == ["admin.example.com:8443"]
    assert client.patch(f"/api/v1/sessions/{sid}", json={"exclusions": []}).json()["exclusions"] == []


def test_a_session_created_without_exclusions_has_an_empty_list(client):
    assert client.post("/api/v1/sessions", json=BASE).json()["exclusions"] == []


@pytest.mark.parametrize("entry", ["payroll intranet", "[10.0.0.5]:8443", "10.0.0.9-1"])
def test_an_exclusion_that_cannot_be_enforced_is_refused(client, entry):
    r = client.post("/api/v1/sessions", json={**BASE, "exclusions": [entry]})
    assert r.status_code == 422 and entry in r.json()["detail"]
    sid = client.post("/api/v1/sessions", json={**BASE, "kind": "general"}).json()["id"]
    r = client.patch(f"/api/v1/sessions/{sid}", json={"exclusions": [entry]})
    assert r.status_code == 422 and entry in r.json()["detail"]
