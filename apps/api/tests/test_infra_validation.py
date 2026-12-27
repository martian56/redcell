import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine

SERVER = {"name": "vps", "host": "203.0.113.7", "username": "root", "authMethod": "password", "password": "x"}
PROXY = {"label": "exit", "url": "http://203.0.113.9:8080", "kind": "http"}


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


@pytest.fixture
def client():
    asyncio.run(_boot())
    with TestClient(app, base_url="http://testserver/api/v1/") as c:
        assert c.post("auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


@pytest.mark.parametrize(("path", "good", "bad", "field"), [
    ("servers", SERVER, {"name": ""}, "Name"),
    ("servers", SERVER, {"name": "   "}, "Name"),
    ("servers", SERVER, {"host": ""}, "Host"),
    ("servers", SERVER, {"host": "bad host; id"}, "Host"),
    ("proxies", PROXY, {"label": ""}, "Label"),
    ("proxies", PROXY, {"url": ""}, "URL"),
    ("proxies", PROXY, {"url": "notaurl"}, "URL"),
    ("proxies", PROXY, {"url": "http://proxy.example:8080/\x7f"}, "URL"),
    ("proxies", PROXY, {"kind": "nope"}, "Kind"),
])
def test_a_bad_value_is_refused_on_create_and_on_edit(client, path, good, bad, field):
    before = client.get(path).json()
    made = client.post(path, json={**good, **bad})
    assert made.status_code == 422 and made.json()["detail"].startswith(field)
    assert client.get(path).json() == before
    row = client.post(path, json=good).json()
    try:
        edited = client.patch(f"{path}/{row['id']}", json=bad)
        assert edited.status_code == 422 and edited.json()["detail"].startswith(field)
        assert client.get(f"{path}/{row['id']}").json() == row
    finally:
        client.delete(f"{path}/{row['id']}")


def test_an_edit_that_leaves_a_field_out_keeps_it(client):
    row = client.post("servers", json={**SERVER, "name": "  vps  "}).json()
    try:
        assert row["name"] == "vps"
        edited = client.patch(f"servers/{row['id']}", json={"region": "eu"}).json()
        assert (edited["name"], edited["host"], edited["region"]) == ("vps", "203.0.113.7", "eu")
    finally:
        client.delete(f"servers/{row['id']}")
