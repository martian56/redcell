"""Operator input to a reverse shell whose connection is gone is refused (issue #432)."""

import pytest
from app.routers.resources import write_shell
from fastapi import HTTPException
from redcell_core.bus import bus
from redcell_core.db import session_scope
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import shells as shells_repo
from redcell_core.schemas import ShellWriteInput


async def _shell(status: str) -> str:
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "shell-write", "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        sh = await shells_repo.create(s, {"session_id": ses.id, "kind": "reverse", "label": "revsh",
                                          "status": status, "remote_addr": "10.0.0.5:4001", "pty": True})
        return sh.id


@pytest.mark.asyncio
async def test_write_to_closed_reverse_shell_is_refused():
    shell_id = await _shell("closed")
    async with session_scope() as s:
        with pytest.raises(HTTPException) as exc:
            await write_shell(shell_id, ShellWriteInput(data="id\n"), s)
    assert exc.value.status_code == 409
    assert "closed" in exc.value.detail


@pytest.mark.asyncio
async def test_write_to_running_reverse_shell_is_accepted():
    shell_id = await _shell("running")
    await bus.connect()
    try:
        async with session_scope() as s:
            assert await write_shell(shell_id, ShellWriteInput(data="id\n"), s) == {"ok": True}
    finally:
        await bus.close()
