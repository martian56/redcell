import pytest
from redcell_core.db import session_scope
from redcell_core.repositories import servers


@pytest.mark.asyncio
async def test_server_secret_encrypted():
    async with session_scope() as s:
        row = await servers.create(s, {"name": "x", "host": "h", "username": "root"}, secret_plain="pw")
        assert row.secret_ref and row.secret_ref != "pw"
        assert await servers.get_secret(s, row.id) == "pw"
