"""Checks for the servers and proxies an operator saves. Each returns the cleaned value or
raises ValueError with a sentence that names the field."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

import httpx

PROXY_KINDS = ("http", "https", "socks5")
_PROXY_SCHEMES = (*PROXY_KINDS, "socks5h")
_LABEL = re.compile(r"(?!-)[\w-]{1,63}(?<!-)")
_IP = re.compile(r"[0-9A-Fa-f.:]+(%[\w.-]+)?")


def is_host(value: str) -> bool:
    if _IP.fullmatch(value):
        try:
            ipaddress.ip_address(value)
            return True
        except ValueError:
            pass
    labels = value.removesuffix(".").split(".")
    return len(value) <= 253 and all(_LABEL.fullmatch(x) for x in labels) and not labels[-1].isdigit()


def clean_name(value: str, field: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"{field} cannot be empty.")
    return value


def clean_host(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Host cannot be empty.")
    if not is_host(value):
        raise ValueError("Host must be a hostname or an IP address, without a user, port or path.")
    return value


def clean_proxy_url(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("URL cannot be empty.")
    has_scheme = "://" in value
    try:
        full = value if has_scheme else f"http://{value}"
        httpx.URL(full)
        parts = urlsplit(full)
        ok = (not re.search(r"\s", value) and parts.scheme in _PROXY_SCHEMES and is_host(parts.hostname or "")
              and parts.port != 0 and (has_scheme or parts.port is not None))
    except (ValueError, httpx.InvalidURL):
        ok = False
    if not ok:
        raise ValueError("URL must look like http://host:8080, socks5://host:1080 or host:port.")
    return value


def clean_proxy_kind(value: str) -> str:
    value = value.strip()
    if value not in PROXY_KINDS:
        raise ValueError(f"Kind must be one of {', '.join(PROXY_KINDS)}.")
    return value
