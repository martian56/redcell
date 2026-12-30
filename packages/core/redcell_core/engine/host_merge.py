"""Match a host being recorded with one on record, and merge what is new into it."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

from .scope import target_host


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def split_host(value: str) -> tuple[str, int | None]:
    """The bare host and the port written with it. A network or a host with a path is returned as it is."""
    text = (value or "").strip()
    rest = text.split("://", 1)[-1].rstrip("/")
    if "/" in rest:
        return text, None
    if not rest or _is_ip(rest):
        return rest.lower(), None
    try:
        port = urlsplit(f"//{rest}").port
    except ValueError:
        return rest.lower(), None
    return target_host(rest) or rest.lower(), port


def is_name(host: str) -> bool:
    return "/" not in host and not _is_ip(host) and any(c.isalpha() for c in host)


def find_host(rows: Iterable[Any], host: str, ip: str | None, *, by_address: bool = False) -> Any | None:
    """The row for this host. Names that share an address stay apart unless `by_address` is set, which is for
    scans of an address, where the name is only what a reverse lookup said."""
    rows = list(rows)
    same_name = next((r for r in rows if split_host(r.host)[0] == host), None)
    address = host if _is_ip(host) else ip if by_address else None
    if same_name is not None and not (by_address and address and same_name.ip not in (None, "", address)):
        return same_name
    if not address:
        return None
    return next((r for r in rows if split_host(r.host)[0] == address), None) or next(
        (r for r in rows if r.ip == address), None) or same_name


def clean_ports(ports: Any) -> list[dict[str, Any]]:
    out = []
    for item in ports if isinstance(ports, list) else []:
        entry = dict(item) if isinstance(item, dict) else {"port": item}
        try:
            entry["port"] = int(entry.get("port"))
        except (TypeError, ValueError):
            continue
        entry["service"] = str(entry.get("service") or "")
        out.append(entry)
    return out


def merge_ports(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add new ports. A known port takes the new service and version only where they say more."""
    merged: dict[int, dict[str, Any]] = {}
    for port in [*clean_ports(old), *clean_ports(new)]:
        known = merged.get(port["port"])
        if known is None:
            merged[port["port"]] = port
            continue
        update = {k: v for k, v in port.items() if v}
        if known.get("service") and not port.get("version"):
            update.pop("service", None)
        merged[port["port"]] = {**known, **update}
    return sorted(merged.values(), key=lambda p: p["port"])


def merge_tech(old: list[str], new: Any) -> list[str]:
    merged = list(old or [])
    seen = {t.lower() for t in merged}
    for tech in new if isinstance(new, list) else []:
        if isinstance(tech, str) and tech.strip() and tech.lower() not in seen:
            seen.add(tech.lower())
            merged.append(tech)
    return merged


def merge_host(row: Any, ip: str | None, ports: Any, tech: Any) -> bool:
    """Write what is new into the row. False when there was nothing new."""
    before = (row.ip, row.ports, row.tech)
    if ip and not row.ip and ip != row.host:
        row.ip = ip
    if ports:
        merged = merge_ports(row.ports or [], ports)
        if merged != row.ports:
            row.ports = merged
    if tech:
        merged_tech = merge_tech(row.tech or [], tech)
        if merged_tech != row.tech:
            row.tech = merged_tech
    return (row.ip, row.ports, row.tech) != before
