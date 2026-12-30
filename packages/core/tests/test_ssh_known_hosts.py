"""Unit tests for SSH known_hosts fallback and read-only preservation."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import asyncssh
import pytest
from redcell_core.engine import ssh as ssh_mod


def test_known_hosts_preserves_readable_readonly_file_and_rejects_changed_key(tmp_path, monkeypatch):
    readonly = tmp_path / "known_hosts"
    readonly.write_text("target.example ssh-ed25519 ORIGINAL\n")
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(readonly))
    monkeypatch.setattr(os, "access", lambda _path, mode: mode == os.R_OK)

    selected = ssh_mod._known_hosts_path()
    assert selected == readonly

    learned = False

    async def fake_get_host_key(host: str, port: int = 22):
        nonlocal learned
        learned = True
        return None

    async def fake_connect(host: str, **opts):
        assert opts["known_hosts"] == str(readonly)
        raise asyncssh.HostKeyNotVerifiable("key mismatch")

    monkeypatch.setattr(asyncssh, "get_server_host_key", fake_get_host_key)
    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    with pytest.raises(asyncssh.HostKeyNotVerifiable):
        asyncio.run(ssh_mod.connect("target.example", password="pw"))
    assert learned is False


def test_new_host_with_a_readonly_file_fails_with_a_clear_message(tmp_path, monkeypatch):
    readonly = tmp_path / "known_hosts"
    pinned = "other.example ssh-ed25519 ORIGINAL\n"
    readonly.write_text(pinned)
    readonly.chmod(0o444)
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(readonly))
    real_open = Path.open
    attempts = []

    def deny_append(self, mode="r", *args, **kwargs):
        if self == readonly and mode == "a":
            raise PermissionError(13, "Permission denied")
        return real_open(self, mode, *args, **kwargs)

    async def fake_get_host_key(host: str, port: int = 22):
        return SimpleNamespace(export_public_key=lambda: b"ssh-ed25519 NEW\n")

    async def fake_connect(host: str, **opts):
        attempts.append(opts["known_hosts"])
        raise asyncssh.HostKeyNotVerifiable("unknown host")

    monkeypatch.setattr(Path, "open", deny_append)
    monkeypatch.setattr(asyncssh, "get_server_host_key", fake_get_host_key)
    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    with pytest.raises(asyncssh.HostKeyNotVerifiable) as caught:
        asyncio.run(ssh_mod.reconnect(None, "target.example", password="pw"))

    message = str(caught.value)
    assert "target.example" in message and str(readonly) in message
    assert "Permission denied" in message and "Make the file writable" in message
    assert attempts == [str(readonly)]
    assert readonly.read_text() == pinned


def test_known_hosts_fails_closed_when_existing_file_is_unreadable(tmp_path, monkeypatch):
    unreadable = tmp_path / "known_hosts"
    unreadable.write_text("target.example ssh-ed25519 ORIGINAL\n")
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(unreadable))
    monkeypatch.setattr(os, "access", lambda _path, _mode: False)

    with pytest.raises(PermissionError, match="cannot be read"):
        ssh_mod._known_hosts_path()


def test_known_hosts_falls_back_when_missing_file_cannot_be_created(tmp_path, monkeypatch):
    missing = tmp_path / "known_hosts"
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(missing))
    real_touch = Path.touch

    def deny_configured_touch(self, *args, **kwargs):
        if self == missing:
            raise PermissionError("read-only directory")
        return real_touch(self, *args, **kwargs)

    monkeypatch.setattr(Path, "touch", deny_configured_touch)

    selected = ssh_mod._known_hosts_path()
    assert selected == Path(tempfile.gettempdir()) / "redcell_known_hosts"
    assert selected.exists()


def test_known_hosts_uses_configured_file_when_writable(tmp_path, monkeypatch):
    writable = tmp_path / "known_hosts"
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(writable))
    monkeypatch.setattr(os, "access", lambda _path, _mode: True)

    selected = ssh_mod._known_hosts_path()
    assert selected == writable
    assert writable.exists()
