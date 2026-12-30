import asyncio
from types import SimpleNamespace

from app.routers import vpn
from cryptography.fernet import InvalidToken
from redcell_core.schemas import UpdateVpnProfileInput

CONFIG = "client\ndev tun\nremote 10.20.30.40 1194\n"


def test_a_new_config_can_be_saved_when_the_old_secret_is_unreadable(monkeypatch):
    saved = {}
    row = SimpleNamespace(kind="openvpn", username=None, summary={})

    async def get(s, vid):
        return row

    async def unreadable(s, vid):
        raise InvalidToken

    async def update(s, vid, data, **secrets):
        saved.update(data, **secrets)
        return row

    async def schema(s, updated):
        return updated

    monkeypatch.setattr(vpn.vpn_repo, "get", get)
    monkeypatch.setattr(vpn.vpn_repo, "secrets", unreadable)
    monkeypatch.setattr(vpn.vpn_repo, "update", update)
    monkeypatch.setattr(vpn, "_schema", schema)

    asyncio.run(vpn.update_profile("v1", UpdateVpnProfileInput(config=CONFIG), s=None))

    assert saved["config"]
    assert saved["secret_ref"] is None
