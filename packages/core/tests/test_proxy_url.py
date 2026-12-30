"""Tests for proxy_url_with_creds and API proxy test URL encoding."""

from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

from redcell_core.engine.run.support import proxy_url_with_creds


def _proxy(url: str, *, kind: str = "http", username: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(url=url, kind=kind, username=username)


def test_encodes_slash_and_hash_in_password() -> None:
    result = proxy_url_with_creds(_proxy("http://10.0.0.9:8080", username="u"), "pa/ss#1")
    assert result == "http://u:pa%2Fss%231@10.0.0.9:8080"
    parts = urlsplit(result)
    assert parts.hostname == "10.0.0.9"
    assert parts.port == 8080
    assert unquote(parts.username or "") == "u"
    assert unquote(parts.password or "") == "pa/ss#1"


def test_encodes_reserved_chars_in_username_and_password() -> None:
    result = proxy_url_with_creds(_proxy("http://10.0.0.9:8080", username="u@org"), "p%41:w?1 2")
    parts = urlsplit(result)
    assert parts.hostname == "10.0.0.9"
    assert parts.port == 8080
    assert unquote(parts.username or "") == "u@org"
    assert unquote(parts.password or "") == "p%41:w?1 2"


def test_adds_scheme_when_missing() -> None:
    assert proxy_url_with_creds(_proxy("10.0.0.9:1080", kind="socks5"), None) == "socks5://10.0.0.9:1080"
    assert proxy_url_with_creds(_proxy("10.0.0.9:8080", kind="http"), None) == "http://10.0.0.9:8080"
    assert (
        proxy_url_with_creds(_proxy("10.0.0.9:1080", kind="socks5", username="op"), "pa/ss#1")
        == "socks5://op:pa%2Fss%231@10.0.0.9:1080"
    )


def test_keeps_existing_login_unchanged() -> None:
    raw = "http://existing:pw@10.0.0.9:8080"
    assert proxy_url_with_creds(_proxy(raw, username="other"), "other/pw#1") == raw


def test_leaves_url_without_creds_when_username_or_secret_missing() -> None:
    assert proxy_url_with_creds(_proxy("http://10.0.0.9:8080", username="u"), None) == "http://10.0.0.9:8080"
    assert proxy_url_with_creds(_proxy("http://10.0.0.9:8080", username="u"), "") == "http://10.0.0.9:8080"
    assert proxy_url_with_creds(_proxy("http://10.0.0.9:8080", username=None), "pa/ss#1") == "http://10.0.0.9:8080"


async def test_api_test_proxy_uses_encoded_shared_helper(monkeypatch) -> None:
    from app.routers import infra

    seen: list[str] = []
    row = SimpleNamespace(
        id="prx-1",
        label="Corp proxy",
        url="http://10.0.0.9:8080",
        kind="http",
        username="u",
    )

    async def fake_get(_s, _pid):
        return row

    async def fake_get_secret(_s, _pid):
        return "pa/ss#1"

    async def fake_probe(url: str):
        seen.append(url)
        return {"ok": True, "latency_ms": 12, "egress_ip": "198.51.100.1", "output": "ok"}

    async def fake_update(_s, _pid, _data):
        return row

    async def fake_notify(*_args, **_kwargs):
        return None

    monkeypatch.setattr(infra.proxies_repo, "get", fake_get)
    monkeypatch.setattr(infra.proxies_repo, "get_secret", fake_get_secret)
    monkeypatch.setattr(infra, "probe_proxy", fake_probe)
    monkeypatch.setattr(infra.proxies_repo, "update", fake_update)
    monkeypatch.setattr(infra.notifications_repo, "notify", fake_notify)

    res = await infra.test_proxy("prx-1", s=SimpleNamespace())
    assert res.ok is True
    assert seen == ["http://u:pa%2Fss%231@10.0.0.9:8080"]
