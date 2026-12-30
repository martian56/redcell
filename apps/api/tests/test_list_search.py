"""The q filter on list endpoints matches the text typed, with % and _ taken literally."""

import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import runs as runs_repo

TEXTS = ["100% done", "100 done", "sqli_blind", "sqliXblind", "C:\\temp"]


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _seed_messages(rid: str) -> None:
    async with session_scope() as s:
        for t in TEXTS:
            await chat_repo.create(s, rid, "operator", t)
        await runs_repo.set_status(s, rid, "stopped")


@pytest.mark.parametrize("q,expected", [
    ("%", ["100% done"]),
    ("_", ["sqli_blind"]),
    ("sqli_blind", ["sqli_blind"]),
    ("0% d", ["100% done"]),
    ("\\", ["C:\\temp"]),
    ("SQLI_BLIND", ["sqli_blind"]),
    ("done", ["100% done", "100 done"]),
])
def test_search_text_is_literal(q, expected):
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Search", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        rid = c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "r", "model": "kimi-k3"}).json()["id"]
        c.portal.call(_seed_messages, rid)
        got = c.get(f"/api/v1/sessions/{sid}/chat", params={"q": q})
        assert got.status_code == 200
        assert [m["text"] for m in got.json()] == expected
