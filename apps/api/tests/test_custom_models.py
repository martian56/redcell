"""A model id that is not in the catalog can be saved in Settings and used for a session and a run."""

import asyncio

from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import providers as providers_repo
from redcell_core.repositories import settings as settings_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


from app.main import app  # noqa: E402

CUSTOM = {"provider": "openrouter", "model": "vendor/text-model"}


def _login(c: TestClient):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


def test_settings_keep_unlisted_models_and_refuse_broken_ones():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        original = c.get("/api/v1/settings").json()

        def save(**llm):
            return c.post("/api/v1/settings", json={**original, "llm": {**original["llm"], **llm}})

        try:
            r = save(**CUSTOM, fallbacks=[CUSTOM], helpers={"see_image": CUSTOM, "speak": {"main": True}})
            assert r.status_code == 200, r.text
            llm = c.get("/api/v1/settings").json()["llm"]
            assert (llm["provider"], llm["model"]) == ("openrouter", "vendor/text-model")
            assert llm["fallbacks"] == [CUSTOM] and llm["helpers"]["see_image"]["model"] == "vendor/text-model"
            for bad, needle in (({"provider": "nowhere", "model": "text-model"}, "no provider"),
                                ({**CUSTOM, "model": ""}, "model id"), ({**CUSTOM, "model": "text model"}, "spaces"),
                                ({"fallbacks": [{**CUSTOM, "model": "x" * 201}]}, "200 characters"),
                                ({"helpers": {"see_image": {**CUSTOM, "model": "a\tb"}}}, "spaces")):
                r = save(**bad)
                assert r.status_code == 422 and needle in r.json()["detail"], (bad, r.text)
        finally:
            assert c.post("/api/v1/settings", json=original).status_code == 200


def test_a_model_saved_before_the_check_does_not_block_other_settings():
    async def legacy():
        async with session_scope() as s:
            row = await settings_repo.get(s)
            before = row.llm["model"]
            row.llm = {**row.llm, "model": "old model"}
        await engine.dispose()
        return before

    asyncio.run(_boot())
    before = asyncio.run(legacy())
    with TestClient(app) as c:
        _login(c)
        body = c.get("/api/v1/settings").json()
        try:
            assert body["llm"]["model"] == "old model"
            assert c.post("/api/v1/settings", json=body).status_code == 200
        finally:
            restored = {**body, "llm": {**body["llm"], "model": before}}
            assert c.post("/api/v1/settings", json=restored).status_code == 200


def test_a_session_and_a_run_take_an_unlisted_model():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        base = {"name": "Unlisted", "client": "QA", "scope": ["*.t"], "targets": ["https://t"]}
        r = c.post("/api/v1/sessions", json={**base, **CUSTOM})
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        r = c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "assess", "provider": "openai", "model": "text-model"})
        assert r.status_code == 200, r.text
        run = r.json()
        assert (run["provider"], run["model"]) == ("openai", "text-model")
        context = c.get(f"/api/v1/runs/{run['id']}/context").json()
        assert context["compactAtTokens"] == 102_400
        assert c.post(f"/api/v1/runs/{run['id']}/stop").status_code == 200
        for bad in ({"provider": "nowhere", "model": "text-model"}, {"provider": "openai", "model": "text model"},
                    {"model": "a\nb"}):
            assert c.post("/api/v1/sessions", json={**base, **bad}).status_code == 422, bad
            assert c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "assess", **bad}).status_code == 422, bad
        c.delete(f"/api/v1/sessions/{sid}")


def test_a_custom_endpoint_counts_as_set_up_once_it_has_an_address():
    async def ready(base):
        async with session_scope() as s:
            if base:
                await creds_repo.set_key(s, "custom", "", base)
            else:
                await creds_repo.delete(s, "custom")
            found = await providers_repo.ready_ids(s)
        await engine.dispose()
        return found

    asyncio.run(_boot())
    try:
        assert "custom" in asyncio.run(ready("http://localhost:9000/v1"))
    finally:
        found = asyncio.run(ready(None))
    assert "custom" not in found and "ollama" in found


def test_a_key_for_an_unknown_provider_is_refused():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/provider-keys", json={"providerId": "opnrouter", "apiKey": "sk-test"})
        assert (r.status_code, r.json()["detail"]) == (422, "There is no provider with id opnrouter.")
        assert "opnrouter" not in [k["providerId"] for k in c.get("/api/v1/provider-keys").json()]
