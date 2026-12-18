import asyncio

from app.main import app  # noqa: E402
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


def _login(c: TestClient):
    r = c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
    assert r.status_code == 200


def test_llm_rotation_round_trips_through_the_api():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        original = c.get("/api/v1/settings").json()
        assert original["llm"]["rotation"] in ("off", "executors")
        try:
            body = {**original, "llm": {**original["llm"], "rotation": "executors",
                                        "fallbacks": [{"provider": "deepseek", "model": "deepseek-v4-pro"}]}}
            saved = c.post("/api/v1/settings", json=body)
            assert saved.status_code == 200
            assert saved.json()["llm"]["rotation"] == "executors"
            again = c.get("/api/v1/settings").json()["llm"]
            assert again["rotation"] == "executors"
            assert again["fallbacks"] == [{"provider": "deepseek", "model": "deepseek-v4-pro"}]
            legacy = {**original, "llm": {k: v for k, v in original["llm"].items() if k != "rotation"}}
            assert c.post("/api/v1/settings", json=legacy).json()["llm"]["rotation"] == "off"
            bad = {**original, "llm": {**original["llm"], "rotation": "random"}}
            assert c.post("/api/v1/settings", json=bad).status_code == 422
        finally:
            c.post("/api/v1/settings", json=original)
