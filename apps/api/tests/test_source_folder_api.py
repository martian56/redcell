import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine

BASE = {"name": "Review", "client": "Acme", "scope": [], "targets": []}


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


@pytest.mark.parametrize("source", ["/", "/srv/../etc", "/var/run/docker.sock", "redcell_secrets"])
def test_a_code_session_cannot_be_created_or_changed_to_a_host_folder(client, source):
    r = client.post("/api/v1/sessions", json={**BASE, "kind": "code", "source": source})
    assert r.status_code == 422 and "source" in r.json()["detail"].lower()

    sid = client.post("/api/v1/sessions", json={**BASE, "kind": "code", "source": "/srv/app"}).json()["id"]
    r = client.patch(f"/api/v1/sessions/{sid}", json={"source": source})
    assert r.status_code == 422 and "source" in r.json()["detail"].lower()
    assert client.get(f"/api/v1/sessions/{sid}").json()["source"] == "/srv/app"


def test_repository_urls_are_still_accepted(client):
    url = "https://github.com/org/repo"
    r = client.post("/api/v1/sessions", json={**BASE, "kind": "code", "source": url})
    assert r.status_code == 200 and r.json()["source"] == url
