"""Pick the captured requests that can stand as evidence for a finding."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from ...repositories.findings import canonical_location

_DEFAULT_PORT = {"http": 80, "https": 443}
_SCANS = ("NMAP_SCAN",)
_METHOD_RE = re.compile(r"^(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+", re.I)
_URL_WITH_QUERY_RE = re.compile(r"[^?]*\w[^?]*\?")
_BODY_NAME_RE = re.compile(r"(?:^|[&\s])([\w.\[\]-]+)=")
_TITLE_PARAM_RES = (
    re.compile(r"[`'\"]([\w.\[\]-]+)[`'\"]\s+(?:\w+\s+)?param", re.I),
    re.compile(r"\bparam(?:eter)?s?:?\s+[`'\"]([\w.\[\]-]+)[`'\"]", re.I),
    re.compile(r"\b([\w-]+)\s+(?:(?:get|post|query|url|body|form|json)\s+)?param(?:eter)?\b", re.I),
    re.compile(r"[?&]([\w.\[\]-]+)="),
)
_NOT_A_PARAM = frozenset({
    "a", "an", "the", "this", "that", "one", "any", "all", "each", "some", "via", "in", "on", "of", "through", "by", "to",
    "get", "post", "put", "query", "url", "uri", "body", "form", "json", "http", "request", "input", "string", "path",
    "user-supplied", "supplied", "controlled", "user-controlled", "unsanitized", "unsanitised", "unvalidated",
    "unescaped", "vulnerable", "hidden", "multiple", "several", "same", "injectable", "reflected", "affected",
})


@dataclass(frozen=True)
class Place:
    host: str
    port: int | None
    path: str
    params: frozenset[str]


def _place(text: str, *, sent: bool) -> Place | None:
    text = text.strip()
    if text.startswith("/"):
        text = f"//{text}"
    elif "://" not in text:
        text = f"//{text}"
    try:
        url = urlsplit(text)
        port, host = url.port, (url.hostname or "").rstrip(".")
    except ValueError:
        return None
    if sent and port is None:
        port = _DEFAULT_PORT.get(url.scheme)
    names = frozenset(k.lower() for k, _ in parse_qsl(url.query, keep_blank_values=True))
    host = canonical_location(f"[{host}]" if ":" in host else host)
    return Place(host, port, unquote(url.path).rstrip("/").lower(), names)


def _body_names(body: str | None) -> set[str]:
    text = (body or "").strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return {str(k).lower() for k in data}
    return {m.lower() for m in _BODY_NAME_RE.findall(text)}


def _title_params(title: str) -> set[str]:
    return {m.lower() for pattern in _TITLE_PARAM_RES for m in pattern.findall(title)} - _NOT_A_PARAM


def _wanted(location: str, default_host: str) -> Place | None:
    text = _METHOD_RE.sub("", (location or "").strip())
    text = text.split()[0].rstrip(",;") if text else ""
    if not text:
        return None
    place = _place(text, sent=False)
    if place is None:
        return None
    if not place.host:
        base = _place(default_host, sent=False) if default_host else None
        if base is None or not base.host:
            return None
        return Place(base.host, base.port, place.path, place.params)
    return place


def matching(entries: Iterable[Any], title: str, location: str, default_host: str = "") -> list[Any]:
    """The entries sent to the finding's path with its parameter, best first. `entries` come newest first."""
    want = _wanted(location, default_host)
    if want is None:
        return []
    in_location = want.params - {"submit"}
    words = _METHOD_RE.sub("", location.strip()).split()[1:]
    note = " ".join(w for w in words if not _URL_WITH_QUERY_RE.match(w))
    in_title = _title_params(f"{title or ''} {note}")
    needed = in_title & in_location or in_location or in_title
    scored = []
    for entry in entries:
        sent = _place(entry.url or "", sent=entry.method not in _SCANS)
        if sent is None or sent.host != want.host:
            continue
        if entry.method in _SCANS:
            if not want.path and (want.port is None or re.search(rf"\b{want.port}\b", entry.response_body or "")):
                scored.append((0, entry))
            continue
        if want.port is not None and sent.port != want.port or sent.path != want.path:
            continue
        names = sent.params | _body_names(entry.request_body)
        if needed and not needed & names:
            continue
        scored.append((1 + 2 * len(in_title & names) + len(in_location & names), entry))
    return [entry for _, entry in sorted(scored, key=lambda pair: -pair[0])]
