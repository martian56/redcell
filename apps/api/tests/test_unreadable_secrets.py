import asyncio

import pytest
from app.main import app
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import Proxy, Server, VpnProfile
from sqlalchemy import update

OTHER_KEY = Fernet(Fernet.generate_key())
WG = ("[Interface]\nPrivateKey = BQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU=\nAddress = 10.66.0.2/32\n\n[Peer]\n"
      "PublicKey = BgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgY=\nAllowedIPs = 10.66.0.0/24\n"
      "Endpoint = 198.51.100.7:51820\n")


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _encrypted_with_another_key(model, row_id, column):
    async with session_scope() as s:
        await s.execute(update(model).where(model.id == row_id).values({column: OTHER_KEY.encrypt(b"x").decode()}))


@pytest.mark.parametrize("path", ["servers", "proxies", "vpn-profiles"])
def test_a_stored_secret_that_cannot_be_decrypted_is_explained(path):
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        if path == "servers":
            made = c.post("/api/v1/servers", json={"name": "s", "host": "10.1.2.3", "username": "root",
                                                   "authMethod": "password", "password": "x"})
            model, column = Server, "secret_ref"
        elif path == "proxies":
            made = c.post("/api/v1/proxies", json={"label": "p", "url": "http://p:8080", "kind": "http",
                                                   "auth": "basic", "username": "u", "password": "x"})
            model, column = Proxy, "secret_ref"
        else:
            made = c.post("/api/v1/vpn-profiles", json={"name": "wg", "config": WG})
            model, column = VpnProfile, "config_ref"
        assert made.status_code == 200, made.text
        rid = made.json()["id"]
        c.portal.call(_encrypted_with_another_key, model, rid, column)
        r = c.post(f"/api/v1/{path}/{rid}/test")
        assert r.status_code == 409, r.text
        assert "REDCELL_SECRET_KEY" in r.json()["detail"]
        assert c.delete(f"/api/v1/{path}/{rid}").status_code == 204
