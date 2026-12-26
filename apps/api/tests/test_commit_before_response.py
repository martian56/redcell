import httpx
from app.main import app
from redcell_core import seed
from redcell_core.db import SessionLocal
from redcell_core.models import AppSettings, Session
from sqlalchemy import select

ADMIN = {"username": "admin", "password": "admin"}


def _client(read, seen: list) -> httpx.AsyncClient:
    async def watched(scope, receive, send):
        async def on_send(message):
            if message["type"] == "http.response.start":
                async with SessionLocal() as s:
                    seen.append(await s.scalar(read))
            await send(message)

        await app(scope, receive, on_send)

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=watched), base_url="http://test")


async def test_saved_settings_are_stored_before_the_response_is_sent():
    await seed.bootstrap()
    seen: list = []
    async with _client(select(AppSettings.llm), seen) as c:
        assert (await c.post("/api/v1/auth/login", json=ADMIN)).status_code == 200
        original = (await c.get("/api/v1/settings")).json()
        try:
            for rotation in ("executors", "off"):
                body = {**original, "llm": {**original["llm"], "rotation": rotation}}
                saved = await c.post("/api/v1/settings", json=body)
                assert saved.json()["llm"]["rotation"] == rotation
                assert seen[-1]["rotation"] == rotation
        finally:
            await c.post("/api/v1/settings", json=original)


async def test_a_new_session_is_stored_before_the_response_is_sent():
    await seed.bootstrap()
    seen: list = []
    async with _client(select(Session.name).where(Session.name == "commit order"), seen) as c:
        assert (await c.post("/api/v1/auth/login", json=ADMIN)).status_code == 200
        made = await c.post("/api/v1/sessions", json={"name": "commit order", "client": "QA", "scope": ["*.t"],
                                                      "targets": ["https://t"]})
        assert made.status_code == 200
        assert seen[-1] == "commit order"
        assert (await c.delete(f"/api/v1/sessions/{made.json()['id']}")).status_code == 204
        assert seen[-1] is None
