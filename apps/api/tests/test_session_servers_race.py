import asyncio

import httpx
from app.main import app
from redcell_core import seed
from redcell_core.db import session_scope
from redcell_core.repositories import session_servers as session_servers_repo
from redcell_core.repositories import sessions as sessions_repo


async def _server(c: httpx.AsyncClient, name: str) -> str:
    made = await c.post("/api/v1/servers", json={"name": name, "host": "10.1.2.3", "username": "root",
                                                 "authMethod": "password", "password": "x"})
    assert made.status_code == 200, made.text
    return made.json()["id"]


async def test_a_detach_waits_for_an_attach_that_is_still_being_saved():
    await seed.bootstrap()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    assert (await c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})).status_code == 200
    first, second = await _server(c, "first"), await _server(c, "second")
    made = await c.post("/api/v1/sessions", json={"name": "race", "client": "QA", "scope": ["*.t"],
                                                  "targets": ["https://t"], "serverId": first})
    sid = made.json()["id"]

    async with session_scope() as s:
        await sessions_repo.update(s, sid, {"server_id": second})
        await session_servers_repo.attach(s, sid, second, "execution")
        detach = asyncio.create_task(
            c.delete(f"/api/v1/sessions/{sid}/servers/{second}", params={"role": "execution"}))
        await asyncio.sleep(0.5)
        assert not detach.done()

    done = await detach
    assert done.status_code == 200 and done.json() == []
    assert (await c.get(f"/api/v1/sessions/{sid}")).json()["serverId"] is None
