"""Operator input to a reverse shell whose connection is gone is refused (issue #432)."""

import pytest
from app.routers.resources import write_shell
from fastapi import HTTPException
from redcell_core.bus import bus, shell_channel, shell_input_channel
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


async def _session_shell(kind: str) -> str:
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "shell-echo", "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        sh = await shells_repo.create(s, {"session_id": ses.id, "kind": kind, "label": kind,
                                          "status": "running", "pty": kind in ("interactive", "reverse")})
        return sh.id


async def _published_by_write(monkeypatch, kind: str, data: str) -> tuple[str, list[tuple[str, str]]]:
    shell_id = await _session_shell(kind)
    published: list[tuple[str, str]] = []

    async def record(channel: str, payload: str) -> None:
        published.append((channel, payload))

    monkeypatch.setattr(bus, "publish", record)
    async with session_scope() as s:
        await write_shell(shell_id, ShellWriteInput(data=data), s)
    return shell_id, published


@pytest.mark.asyncio
async def test_line_mode_echo_is_published_before_the_input(monkeypatch):
    shell_id, published = await _published_by_write(monkeypatch, "tool", "ab\x7fc\r")
    assert published == [
        (shell_channel(shell_id), "ab\b \bc\r"),
        (shell_input_channel(shell_id), "ab\x7fc\r"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["interactive", "reverse"])
async def test_shells_that_echo_themselves_get_no_local_echo(monkeypatch, kind):
    shell_id, published = await _published_by_write(monkeypatch, kind, "id\r")
    assert published == [(shell_input_channel(shell_id), "id\r")]


@pytest.mark.asyncio
async def test_write_to_a_terminal_that_failed_to_open_is_refused():
    shell_id = await _session_shell("interactive")
    async with session_scope() as s:
        await shells_repo.set_status(s, shell_id, "closed")
        with pytest.raises(HTTPException) as exc:
            await write_shell(shell_id, ShellWriteInput(data="id\n"), s)
    assert exc.value.status_code == 409
