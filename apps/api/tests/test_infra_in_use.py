import asyncio

from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import sessions as sessions_repo

BASE = {"name": "S", "client": "C", "scope": ["10.0.0.0/24"], "targets": ["10.0.0.5"]}


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


def _server(c, name):
    r = c.post("/api/v1/servers", json={"name": name, "host": "10.1.2.3", "username": "root",
                                        "authMethod": "password", "password": "x"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _proxy(c):
    r = c.post("/api/v1/proxies", json={"label": "p", "url": "http://p:8080", "kind": "http", "auth": "open"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_a_proxy_a_session_uses_cannot_be_deleted():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        pid = _proxy(c)
        sid = c.post("/api/v1/sessions", json={**BASE, "proxyId": pid}).json()["id"]
        r = c.delete(f"/api/v1/proxies/{pid}")
        assert r.status_code == 409 and "1 session uses this proxy" in r.json()["detail"]
        assert c.get(f"/api/v1/sessions/{sid}").json()["proxyId"] == pid
        assert c.patch(f"/api/v1/sessions/{sid}", json={"proxyId": None}).status_code == 200
        assert c.delete(f"/api/v1/proxies/{pid}").status_code == 204
        c.delete(f"/api/v1/sessions/{sid}")


def test_a_server_a_session_uses_cannot_be_deleted_in_any_role():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        execution, pivot = _server(c, "exec"), _server(c, "pivot")
        sid = c.post("/api/v1/sessions", json={**BASE}).json()["id"]
        for server, role in ((execution, "execution"), (pivot, "pivot")):
            assert c.post(f"/api/v1/sessions/{sid}/servers", json={"serverId": server, "role": role}).status_code == 200
            r = c.delete(f"/api/v1/servers/{server}")
            assert r.status_code == 409 and "1 session uses this server" in r.json()["detail"]
        c.delete(f"/api/v1/sessions/{sid}/servers/{pivot}", params={"role": "pivot"})
        assert c.delete(f"/api/v1/servers/{pivot}").status_code == 204
        c.delete(f"/api/v1/sessions/{sid}")
        assert c.delete(f"/api/v1/servers/{execution}").status_code == 204


async def _point_at_missing(sid):
    async with session_scope() as s:
        await sessions_repo.update(s, sid, {"server_id": "srv-gone", "proxy_id": "px-gone"})


def test_deleting_something_already_gone_is_not_found_even_if_a_session_names_it():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={**BASE}).json()["id"]
        c.portal.call(_point_at_missing, sid)
        assert c.delete("/api/v1/servers/srv-gone").status_code == 404
        assert c.delete("/api/v1/proxies/px-gone").status_code == 404
        c.delete(f"/api/v1/sessions/{sid}")
