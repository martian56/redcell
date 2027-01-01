import pytest
from redcell_core.db import session_scope
from redcell_core.models import Host, Listener, Shell
from redcell_core.repositories import hosts, listeners, servers, shells
from sqlalchemy import delete


@pytest.mark.asyncio
async def test_server_secret_encrypted():
    async with session_scope() as s:
        row = await servers.create(s, {"name": "x", "host": "h", "username": "root"}, secret_plain="pw")
        assert row.secret_ref and row.secret_ref != "pw"
        assert await servers.get_secret(s, row.id) == "pw"


@pytest.mark.asyncio
async def test_hosts_shells_and_listeners_have_a_fixed_order():
    sid = "ses-order"
    async with session_scope() as s:
        for model in (Host, Shell, Listener):
            await s.execute(delete(model).where(model.session_id == sid))
        for n in (3, 1, 5, 2, 4):
            day = f"2026-01-0{(n + 1) // 2}"
            s.add(Host(id=f"h-{n}", session_id=sid, host=f"10.0.0.{(n + 1) // 2}"))
            s.add(Shell(id=f"sh-{n}", session_id=sid, created_at=day, kind="reverse", label="x"))
            s.add(Listener(id=f"ls-{n}", session_id=sid, created_at=day, kind="tcp", bind="0.0.0.0:1"))
        await s.flush()
        for repo, prefix in ((hosts, "h"), (shells, "sh"), (listeners, "ls")):
            pages = [await repo.list_for_session(s, sid, limit=2, offset=offset) for offset in (0, 2, 4)]
            assert [row.id for page in pages for row in page] == [f"{prefix}-{n}" for n in range(1, 6)]
        for model in (Host, Shell, Listener):
            await s.execute(delete(model).where(model.session_id == sid))
