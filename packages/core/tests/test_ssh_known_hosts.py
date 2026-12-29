"""Unit tests for SSH known_hosts writable-path fallback."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from redcell_core.engine import ssh as ssh_mod


def test_known_hosts_falls_back_when_configured_file_is_not_writable(tmp_path, monkeypatch):
    readonly = tmp_path / "known_hosts"
    readonly.write_text("existing ssh-ed25519 AAAA\n")
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(readonly))
    monkeypatch.setattr(os, "access", lambda _path, _mode: False)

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
