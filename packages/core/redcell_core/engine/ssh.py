"""SSH connections with host-key verification (trust on first use).

Every SSH client REDCELL opens verifies the server against a persisted
known_hosts file: the key is recorded the first time a host is seen and checked
on every later connection, so a man-in-the-middle that swaps the key after first
contact is rejected instead of silently trusted."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import asyncssh


def _known_hosts_path() -> Path:
    configured = os.environ.get("REDCELL_KNOWN_HOSTS") or "/var/lib/redcell/known_hosts"
    path = Path(configured)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()
    except OSError:
        if path.exists():
            raise
        fallback = Path(tempfile.gettempdir()) / "redcell_known_hosts"
        fallback.touch(exist_ok=True)
        return fallback
    if not os.access(path, os.R_OK):
        raise PermissionError(f"The SSH known hosts file {path} cannot be read. Give REDCELL read access to it.")
    return path


def _host_pattern(host: str, port: int) -> str:
    return host if port == 22 else f"[{host}]:{port}"


def _host_known(path: Path, host: str, port: int) -> bool:
    pattern = _host_pattern(host, port)
    try:
        with path.open() as f:
            return any(line.split(" ", 1)[0] == pattern for line in f)
    except OSError:
        return False


async def _learn(path: Path, host: str, port: int) -> None:
    key = await asyncssh.get_server_host_key(host, port=port)
    if key is None:
        raise asyncssh.HostKeyNotVerifiable(f"no host key offered by {host}")
    line = f"{_host_pattern(host, port)} {key.export_public_key().decode().strip()}\n"
    try:
        with path.open("a") as f:
            f.write(line)
    except OSError as exc:
        raise asyncssh.HostKeyNotVerifiable(
            f"{_host_pattern(host, port)} is not in the SSH known hosts file {path}, and its key could not be saved "
            f"there ({exc.strerror or exc}). Make the file writable or add the host's key to it, then connect again."
        ) from exc


async def connect(host: str, *, username: str | None = None, password: str | None = None,
                  private_key: str | None = None, secret: str | None = None, port: int = 22):
    if secret is not None:
        if "PRIVATE KEY" in secret:
            private_key = secret
        else:
            password = secret
    opts: dict = {"username": username or "root", "port": port, "keepalive_interval": 30,
                  "keepalive_count_max": 3}
    if private_key:
        opts["client_keys"] = [asyncssh.import_private_key(private_key)]
    elif password:
        opts["password"] = password
    path = _known_hosts_path()
    known = _host_known(path, host, port)
    try:
        return await asyncssh.connect(host, known_hosts=str(path), **opts)
    except asyncssh.HostKeyNotVerifiable:
        if known:
            raise
        await _learn(path, host, port)
        return await asyncssh.connect(host, known_hosts=str(path), **opts)


RETRY_DELAY = 1.0
CONNECT_TIMEOUT = 30.0


async def _connect_in_time(host: str, **kwargs):
    try:
        return await asyncio.wait_for(connect(host, **kwargs), CONNECT_TIMEOUT)
    except TimeoutError as exc:
        raise TimeoutError(str(exc) or f"no SSH connection to {host} after {CONNECT_TIMEOUT:g} seconds") from exc


async def reconnect(conn, host: str, *, attempts: int = 3, **kwargs):
    """Return conn while it is open, otherwise a fresh connection. Network errors are
    retried with a growing pause; a rejected key or login is raised at once."""
    if conn is not None and not conn.is_closed():
        return conn
    for attempt in range(attempts):
        try:
            return await _connect_in_time(host, **kwargs)
        except (OSError, asyncssh.ConnectionLost):
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(RETRY_DELAY * 2**attempt)
