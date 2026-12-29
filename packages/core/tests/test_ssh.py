"""Unit tests for SSH host key pinning (trust on first use)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import asyncssh
import pytest
from redcell_core.engine import ssh as ssh_mod


class _FakeKey:
    def __init__(self, text: str) -> None:
        self._text = text

    def export_public_key(self) -> bytes:
        return self._text.encode()


def test_host_pattern_and_known_lookup(tmp_path):
    assert ssh_mod._host_pattern("10.0.0.5", 22) == "10.0.0.5"
    assert ssh_mod._host_pattern("10.0.0.5", 2222) == "[10.0.0.5]:2222"

    known = tmp_path / "known_hosts"
    assert ssh_mod._host_known(known, "10.0.0.5", 22) is False

    known.write_text("10.0.0.5 ssh-ed25519 AAAAC3\n[10.0.0.6]:2222 ssh-ed25519 BBBBC3\n")
    assert ssh_mod._host_known(known, "10.0.0.5", 22) is True
    assert ssh_mod._host_known(known, "10.0.0.5", 2222) is False
    assert ssh_mod._host_known(known, "10.0.0.6", 2222) is True


def test_connect_learns_first_host_key_and_reuses_it(tmp_path, monkeypatch):
    known = tmp_path / "known_hosts"
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(known))

    calls: list[dict] = []

    async def fake_get_host_key(host: str, port: int = 22):
        assert (host, port) == ("target.example", 2222)
        return _FakeKey("ssh-ed25519 AAAATESTKEY\n")

    async def fake_connect(host: str, **opts):
        calls.append({"host": host, **opts})
        if len(calls) == 1:
            raise asyncssh.HostKeyNotVerifiable("unknown host")
        return SimpleNamespace(host=host, opts=opts)

    monkeypatch.setattr(asyncssh, "get_server_host_key", fake_get_host_key)
    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    conn = asyncio.run(ssh_mod.connect("target.example", username="op", password="pw", port=2222))
    assert conn.host == "target.example"
    assert len(calls) == 2
    assert [c["known_hosts"] for c in calls] == [str(known), str(known)]
    assert "[target.example]:2222 ssh-ed25519 AAAATESTKEY" in known.read_text()


def test_connect_rejects_changed_key_for_known_host(tmp_path, monkeypatch):
    known = tmp_path / "known_hosts"
    known.write_text("target.example ssh-ed25519 ORIGINAL\n")
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(known))

    learned = False

    async def fake_get_host_key(host: str, port: int = 22):
        nonlocal learned
        learned = True
        return _FakeKey("ssh-ed25519 ATTACKER")

    async def fake_connect(host: str, **opts):
        raise asyncssh.HostKeyNotVerifiable("key mismatch")

    monkeypatch.setattr(asyncssh, "get_server_host_key", fake_get_host_key)
    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    with pytest.raises(asyncssh.HostKeyNotVerifiable):
        asyncio.run(ssh_mod.connect("target.example", password="pw"))
    assert learned is False
    assert known.read_text() == "target.example ssh-ed25519 ORIGINAL\n"


def test_connect_fails_when_server_offers_no_host_key(tmp_path, monkeypatch):
    known = tmp_path / "known_hosts"
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(known))

    async def fake_get_host_key(host: str, port: int = 22):
        return None

    async def fake_connect(host: str, **opts):
        raise asyncssh.HostKeyNotVerifiable("unknown host")

    monkeypatch.setattr(asyncssh, "get_server_host_key", fake_get_host_key)
    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    with pytest.raises(asyncssh.HostKeyNotVerifiable):
        asyncio.run(ssh_mod.connect("target.example", password="pw"))
    assert known.read_text() == ""


def test_connect_treats_private_key_secret_as_client_key(tmp_path, monkeypatch):
    known = tmp_path / "known_hosts"
    known.write_text("target.example ssh-ed25519 ORIGINAL\n")
    monkeypatch.setenv("REDCELL_KNOWN_HOSTS", str(known))

    captured: dict = {}

    monkeypatch.setattr(asyncssh, "import_private_key", lambda text: ("IMPORTED", text))

    async def fake_connect(host: str, **opts):
        captured.update(opts)
        return SimpleNamespace(host=host)

    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    pem = "synthetic " + "PRIVATE KEY" + " fixture"
    asyncio.run(ssh_mod.connect("target.example", secret=pem))
    assert captured["client_keys"] == [("IMPORTED", pem)]
    assert "password" not in captured

    captured.clear()
    asyncio.run(ssh_mod.connect("target.example", secret="hunter2"))
    assert captured["password"] == "hunter2"
    assert "client_keys" not in captured
