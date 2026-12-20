"""A new run without a model takes the session's model, then the session's latest run's, then the Settings default."""

import asyncio

from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


from app.main import app  # noqa: E402


def _session(c: TestClient, **extra) -> str:
    body = {"name": "Model fallback", "client": "QA", "scope": ["*.t"], "targets": ["https://t"], **extra}
    return c.post("/api/v1/sessions", json=body).json()["id"]


def _run(c: TestClient, sid: str, **extra) -> dict:
    r = c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "assess", **extra})
    assert r.status_code == 200, r.text
    run = r.json()
    assert c.post(f"/api/v1/runs/{run['id']}/stop").status_code == 200
    return run


def test_run_model_falls_back_to_session_then_latest_run():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200

        sid = _session(c, provider="openrouter", model="deepseek/deepseek-v4.1-flash-1214:tee")
        run = _run(c, sid)
        assert (run["provider"], run["model"]) == ("openrouter", "deepseek/deepseek-v4.1-flash-1214:tee")
        run = _run(c, sid, model="deepseek/deepseek-v4.1-flash-1214:tee")
        assert run["provider"] == "openrouter"
        run = _run(c, sid, model="gpt-5", provider="openai")
        assert (run["provider"], run["model"]) == ("openai", "gpt-5")

        r = c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "assess", "provider": "openai"})
        assert r.status_code == 422

        llm = c.get("/api/v1/settings").json()["llm"]
        bare = _session(c)
        run = _run(c, bare)
        assert (run["provider"], run["model"]) == (llm["provider"], llm["model"])
        assert run["model"]
        _run(c, bare, model="gpt-5", provider="openai")
        run = _run(c, bare)
        assert (run["provider"], run["model"]) == ("openai", "gpt-5")
