"""A run started without a name is named from its instruction, else by its number and date."""

import asyncio

from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


from app.main import app  # noqa: E402


def _run(c: TestClient, sid: str, **body) -> dict:
    r = c.post(f"/api/v1/sessions/{sid}/runs", json={"model": "kimi-k3", **body})
    assert r.status_code == 200, r.text
    run = r.json()
    assert c.post(f"/api/v1/runs/{run['id']}/stop").status_code == 200
    return run


def test_default_run_names():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Run names", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]

        assert _run(c, sid, name="  Nightly retest ")["name"] == "  Nightly retest "
        assert _run(c, sid, name="Full assessment", instruction="Check the API")["name"] == "Full assessment"

        named = _run(c, sid, instruction="Review the login and password reset flow\nread only, no exploits")
        assert named["name"] == "Review the login and password reset..."
        assert _run(c, sid, name="", instruction="Retest the fixes")["name"] == "Retest the fixes"
        assert _run(c, sid, name="   ", instruction="Retest the fixes")["name"] == "Retest the fixes"

        assert _run(c, sid)["name"].startswith("Run 6, ")
        assert _run(c, sid, instruction="  \n ")["name"].startswith("Run 7, ")
        c.delete(f"/api/v1/sessions/{sid}")


def test_only_the_first_run_falls_back_to_the_brief():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        body = {"name": "Brief", "client": "QA", "scope": ["*.t"], "targets": ["https://t"],
                "brief": "Retest the fixes"}
        sid = c.post("/api/v1/sessions", json=body).json()["id"]
        assert _run(c, sid, instruction="  ")["name"] == "Retest the fixes"
        assert _run(c, sid)["name"].startswith("Run 2, ")
        other = c.post("/api/v1/sessions", json=body).json()["id"]
        assert _run(c, other, instruction="Check the API")["name"] == "Check the API"
        for made in (sid, other):
            c.delete(f"/api/v1/sessions/{made}")
