"""Operator terminal: an interactive shell driven from the Terminals panel.
Keystrokes arrive on `shellin:{id}`; on Enter the buffered line runs in the
execution backend and output streams back on `shell:{id}`. Each command is a
fresh exec, so the working directory does not persist between commands."""

from __future__ import annotations

from ..bus import Bus, shell_channel, shell_input_channel
from ..config import settings
from ..db import session_scope
from ..repositories import settings as settings_repo
from ..repositories import shells as shells_repo
from ..schemas import ExecutionSettings

_PROMPT = "\x1b[38;5;43moperator@kali\x1b[0m:~$ "


async def _vpn_session_backend(shell_id: str | None, exec_cfg: ExecutionSettings):
    if not shell_id or settings.run_mode != "live":
        return None
    from ..repositories import servers as servers_repo
    from ..repositories import session_servers as session_servers_repo
    from ..repositories import sessions as sessions_repo
    from .execution import build_backend

    async with session_scope() as s:
        shell = await shells_repo.get(s, shell_id)
        session = await sessions_repo.get(s, shell.session_id) if shell else None
        state = (session.vpn_state or {}) if session else {}
        if session is None or not session.vpn_profile_id or state.get("status") not in ("connected", "reconnecting"):
            return None
        attached = await session_servers_repo.list_for_session(s, session.id)
        server_id = next((a.server_id for a in attached if a.role == "execution"), None) or session.server_id
        server = await servers_repo.get(s, server_id) if server_id else None
        secret = await servers_repo.get_secret(s, server_id) if server is not None else None
        name = f"redcell-exec-{session.id[:12]}"
        kind = state.get("kind")
    backend = build_backend(exec_cfg, server=server, server_secret=secret, name=name, vpn=kind)
    try:
        probe = await backend.run("echo rc-vpn-shell")
    except Exception:
        return None
    if "rc-vpn-shell" not in (probe.output or ""):
        if server is not None:
            await backend.close()
        return None
    return backend


async def _make_backend(shell_id: str | None = None):
    async with session_scope() as s:
        cfg = await settings_repo.get(s)
    exec_cfg = ExecutionSettings(**cfg.execution) if cfg.execution else ExecutionSettings()
    from .execution import LocalDockerBackend, SimBackend, SSHBackend

    vpn_backend = await _vpn_session_backend(shell_id, exec_cfg)
    if vpn_backend is not None:
        return vpn_backend

    if settings.run_mode == "live" and exec_cfg.backend == "local-docker":
        b = LocalDockerBackend(exec_cfg.docker_image, name="redcell-opsh")
        try:
            await b.ensure()
            return b
        except Exception:
            return SimBackend()
    if settings.run_mode == "live" and exec_cfg.backend == "ssh-vps" and exec_cfg.ssh_host:
        return SSHBackend(exec_cfg.ssh_host, exec_cfg.ssh_user or "root")
    return SimBackend()


async def run_operator_shell(bus: Bus, shell_id: str) -> None:
    backend = await _make_backend(shell_id)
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
                # stop if the operator closed the terminal
                async with session_scope() as s:
                    if await shells_repo.get(s, shell_id) is None:
                        return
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
