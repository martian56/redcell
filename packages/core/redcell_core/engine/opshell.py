"""Operator terminal: an interactive shell driven from the Terminals panel.
Keystrokes arrive on `shellin:{id}`; on Enter the buffered line runs in the
execution backend and output streams back on `shell:{id}`. Each command is a
fresh exec, so the working directory does not persist between commands."""

from __future__ import annotations

import asyncio

from ..bus import Bus, shell_channel, shell_input_channel
from ..config import settings
from ..db import session_scope
from ..logs import get_logger
from ..repositories import proxies as proxies_repo
from ..repositories import servers as servers_repo
from ..repositories import session_servers as session_servers_repo
from ..repositories import sessions as sessions_repo
from ..repositories import settings as settings_repo
from ..repositories import shells as shells_repo
from ..schemas import ExecutionSettings
from .execution import OnOutput, SimBackend, build_backend
from .run.support import proxy_url_with_creds

_PROMPT = "\x1b[38;5;43moperator@kali\x1b[0m:~$ "
_CLOSE_POLL_SECONDS = 1.0
_starting: dict[str, asyncio.Lock] = {}


class TerminalError(RuntimeError):
    pass


async def _make_backend(shell_id: str, on_status: OnOutput | None = None):
    """The place this terminal's commands run: the session's own server, proxy and VPN."""
    if settings.run_mode != "live":
        return SimBackend()
    server = secret = proxy_url = None
    async with session_scope() as s:
        cfg = await settings_repo.get(s)
        exec_cfg = ExecutionSettings(**cfg.execution) if cfg.execution else ExecutionSettings()
        shell = await shells_repo.get(s, shell_id)
        session = await sessions_repo.get(s, shell.session_id) if shell else None
        if session is None:
            raise TerminalError("its session no longer exists")
        attached = {a.role: a.server_id for a in await session_servers_repo.list_for_session(s, session.id)}
        server_id = attached.get("execution") or session.server_id
        if session.kind == "mobile":
            server_id = attached.get("mobile") or server_id
        if server_id:
            server = await servers_repo.get(s, server_id)
            if server is None:
                raise TerminalError("the server picked for this session no longer exists")
            secret = await servers_repo.get_secret(s, server_id)
        if session.proxy_id:
            proxy = await proxies_repo.get(s, session.proxy_id)
            if proxy is None:
                raise TerminalError("the proxy picked for this session no longer exists")
            proxy_url = proxy_url_with_creds(proxy, await proxies_repo.get_secret(s, session.proxy_id))
        needs_vpn = bool(session.vpn_profile_id)
        vpn_state = session.vpn_state or {}
        exec_name = f"redcell-exec-{session.id[:12]}"
    if needs_vpn:
        if vpn_state.get("status") not in ("connected", "reconnecting"):
            raise TerminalError("this session goes out through a VPN that is not connected. "
                                "The VPN connects when a run starts, so open a terminal then")
        backend = build_backend(exec_cfg, server=server, server_secret=secret, name=exec_name,
                                vpn=vpn_state.get("kind"))
        try:
            probe = await backend.run("echo rc-vpn-shell")
            if "rc-vpn-shell" not in (probe.output or ""):
                raise TerminalError("the container that holds this session's VPN is not running")
        except BaseException:
            await _release(backend)
            raise
        return backend
    backend = build_backend(exec_cfg, server=server, server_secret=secret, proxy_url=proxy_url, name="redcell-opsh")
    try:
        async with _starting.setdefault(getattr(backend, "host", "local"), asyncio.Lock()):
            await backend.ensure(on_status=on_status)
    except BaseException:
        await _release(backend)
        raise
    return backend


async def _release(backend) -> None:
    if backend.kind == "remote-docker":
        await backend.close()


async def _is_open(shell_id: str) -> bool:
    async with session_scope() as s:
        shell = await shells_repo.get(s, shell_id)
        return (shell is not None and shell.status != "closed"
                and await sessions_repo.get(s, shell.session_id) is not None)


async def _wait_closed(shell_id: str) -> None:
    while True:
        try:
            if not await _is_open(shell_id):
                return
        except Exception as exc:
            get_logger("engine.opshell").warning("could not check terminal %s: %s", shell_id, type(exc).__name__)
        await asyncio.sleep(_CLOSE_POLL_SECONDS)


async def run_operator_shell(bus: Bus, shell_id: str) -> None:
    """Serve one terminal until the operator closes it. Closing also stops a command that is still running."""
    if not await _is_open(shell_id):
        return
    serving = asyncio.create_task(_serve(bus, shell_id))
    closed = asyncio.create_task(_wait_closed(shell_id))
    try:
        await asyncio.wait({serving, closed}, return_when=asyncio.FIRST_COMPLETED)
        if serving.done():
            serving.result()
    finally:
        for task in (serving, closed):
            task.cancel()
        await asyncio.gather(serving, closed, return_exceptions=True)


async def _open_backend(bus: Bus, shell_id: str):
    async def status(line: str) -> None:
        await bus.publish(shell_channel(shell_id), f"# {line}\r\n")

    try:
        return await _make_backend(shell_id, status)
    except Exception as exc:
        reason = str(exc) or type(exc).__name__
        try:
            await bus.publish(shell_channel(shell_id), f"\x1b[31m# could not open this terminal: {reason}\x1b[0m\r\n")
        finally:
            async with session_scope() as s:
                await shells_repo.set_status(s, shell_id, "closed")
        return None


async def _serve(bus: Bus, shell_id: str) -> None:
    backend = await _open_backend(bus, shell_id)
    if backend is None:
        return
    try:
        await _read_commands(bus, shell_id, backend)
    finally:
        await _release(backend)


async def _read_commands(bus: Bus, shell_id: str, backend) -> None:
    where = "session VPN container" if getattr(backend, "vpn", None) else backend.kind
    await bus.publish(shell_channel(shell_id),
                      f"\x1b[38;5;43m# {where} terminal ready\x1b[0m\r\n{_PROMPT}")
    buf = ""
    async for chunk in bus.subscribe(shell_input_channel(shell_id)):
        echo = ""
        for ch in chunk:
            if ch in ("\r", "\n"):
                cmd = buf.strip()
                buf = ""
                await bus.publish(shell_channel(shell_id), echo + "\r\n")
                echo = ""
                if cmd:
                    try:
                        await backend.run(cmd, on_output=lambda line: bus.publish(shell_channel(shell_id), line))
                    except Exception as exc:
                        await bus.publish(shell_channel(shell_id), f"error: {exc}\r\n")
                await bus.publish(shell_channel(shell_id), _PROMPT)
            elif ch == "\x7f":  # backspace
                if buf:
                    buf = buf[:-1]
                    echo += "\b \b"
            else:
                buf += ch
                echo += ch
        if echo:
            await bus.publish(shell_channel(shell_id), echo)
