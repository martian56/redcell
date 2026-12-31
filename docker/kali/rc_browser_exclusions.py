from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import os
import re
import socket
import sys
import tempfile
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlparse

EXCLUSIONS_FILE = "/tmp/rc-browser-exclusions.json"
GUARD_READY_FILE = "/tmp/rc-browser-guard.ready"
BLOCKED_FILE = "/tmp/rc-browser-blocked.json"
BLOCKED_BUFFER = 200
PROXY_HOST = "127.0.0.1"
PROXY_PORT = 9223
CONNECT_SECONDS = 10
ADDRESS_TTL_SECONDS = 5
UNREADABLE = "the exclusion list could not be read, so every browser request is blocked until it is set again"
NO_PROXY_VARIABLES = ("no_proxy", "NO_PROXY")
_UPSTREAM_ENV_ORDER = ("all_proxy", "ALL_PROXY", "https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY")
_UPSTREAM_DEFAULT_PORTS = {"http": 80, "https": 443, "socks5": 1080, "socks5h": 1080}
_MAX_PROXY_RESPONSE_BYTES = 65536
_SOCKS_HOST_RE = re.compile(r"[A-Za-z0-9._:\[\]-]+")
_PLAIN_HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "TRACE"})
_SERVER_FIRST_PORTS = frozenset({21, 22, 25, 110, 143, 465, 587, 993, 995})
_HTTP_TOKEN_RE = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_STRIP_HOP_HEADERS = frozenset({
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "proxy-connection",
    "te",
    "trailer",
    "upgrade",
})
_PROTECTED_HEADERS = frozenset({"host", "content-length", "transfer-encoding"})
_DROP_RESPONSE_HOP_HEADERS = frozenset({"connection", "proxy-connection", "keep-alive"})

_NETWORK_SCHEMES = frozenset({"http", "https", "ws", "wss", "ftp"})
_BRACKETED_RE = re.compile(r"\[([^\[\]]+)\](?::\d*)?")
_OCTET_PIECE = r"(?:\d{1,3}-\d{0,3}|-\d{0,3}|\d{1,3})"
_OCTET = rf"(?:{_OCTET_PIECE}(?:,{_OCTET_PIECE})*|\*)"
_OCTET_RANGE_RE = re.compile(rf"(?:{_OCTET}\.){{3}}{_OCTET}")
_ANY_OCTET = frozenset(range(256))
_MAPPED_FIRST = ipaddress.IPv6Address("::ffff:0.0.0.0")
_MAPPED_LAST = ipaddress.IPv6Address("::ffff:255.255.255.255")


class ExclusionsUnreadable(Exception):
    def __init__(self) -> None:
        super().__init__(UNREADABLE)


class _BlockedRequest(Exception):
    def __init__(self, target_url: str, host: str, unreadable: bool) -> None:
        self.target_url = target_url
        self.host = host
        self.unreadable = unreadable


@dataclass(frozen=True)
class _ParsedHttpRequest:
    method: str
    origin_target: str
    version: str
    header_lines: list[str]
    drop_headers: frozenset[str]
    body_mode: str
    content_length: int


class _BufferedReader:
    def __init__(self, reader: Any, initial: bytes = b"") -> None:
        self._reader = reader
        self._buf = bytearray(initial)

    def has_buffered(self) -> bool:
        return bool(self._buf)

    async def read_some(self, n: int = 4096) -> bytes:
        if self._buf:
            out = bytes(self._buf[:n])
            del self._buf[:n]
            return out
        return await self._reader.read(n)

    async def read_exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            chunk = await self.read_some(n - len(out))
            if not chunk:
                raise EOFError("unexpected EOF in HTTP request body")
            out.extend(chunk)
        return bytes(out)

    async def read_line_crlf(self, max_bytes: int) -> bytes:
        while True:
            idx = self._buf.find(b"\r\n")
            if idx != -1:
                end = idx + 2
                if end > max_bytes:
                    raise OSError("HTTP request line too large")
                line = bytes(self._buf[:end])
                del self._buf[:end]
                return line
            if len(self._buf) > max_bytes:
                raise OSError("HTTP request line too large")
            chunk = await self._reader.read(4096)
            if not chunk:
                raise EOFError("unexpected EOF in HTTP request")
            self._buf.extend(chunk)

    async def read_http_head(self, max_bytes: int) -> bytes | None:
        while True:
            sep = self._buf.find(b"\r\n\r\n")
            if sep != -1:
                if sep > max_bytes:
                    raise OSError("HTTP request header too large")
                head = bytes(self._buf[:sep])
                del self._buf[:sep + 4]
                return head
            if len(self._buf) > max_bytes:
                raise OSError("HTTP request header too large")
            chunk = await self._reader.read(4096)
            if not chunk:
                if not self._buf:
                    return None
                raise EOFError("unexpected EOF in HTTP request header")
            self._buf.extend(chunk)


def _proxy_auth_header(proxy: UpstreamProxy) -> str | None:
    if proxy.username is None:
        return None
    raw_creds = f"{proxy.username}:{proxy.password or ''}".encode()
    token = base64.b64encode(raw_creds).decode("ascii")
    return f"Proxy-Authorization: Basic {token}"


def _http_authority(target_host: str, target_port: int, *, omit_default_http_port: bool = False) -> str:
    if any(ch in target_host for ch in ("\r", "\n", " ", "\t")):
        raise OSError("invalid target host for HTTP CONNECT")
    host_part = f"[{target_host}]" if ":" in target_host else target_host
    if omit_default_http_port and target_port == 80:
        return host_part
    return f"{host_part}:{target_port}"


def _could_be_plain_http(data: bytes) -> bool:
    if not data:
        return True
    space = data.find(b" ")
    try:
        token = data.decode("ascii") if space == -1 else data[:space].decode("ascii")
    except UnicodeDecodeError:
        return False
    if space == -1:
        return any(method.startswith(token) for method in _PLAIN_HTTP_METHODS)
    return token in _PLAIN_HTTP_METHODS


def _validate_host_header(val: str) -> str:
    if not val or "@" in val or any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in "/\\" for ch in val):
        raise OSError("malformed Host header")
    if val.startswith("["):
        m = _BRACKETED_RE.fullmatch(val)
        if m is None:
            raise OSError("malformed Host header")
        try:
            ipaddress.IPv6Address(m.group(1))
        except ValueError as exc:
            raise OSError("malformed Host header") from exc
        return m.group(1).lower()
    if ":" in val:
        host_part, _, port_part = val.partition(":")
        if not host_part or ":" in port_part or not port_part.isdigit() or int(port_part) > 65535:
            raise OSError("malformed Host header")
    hdr_host = target_host(val)
    if not hdr_host:
        raise OSError("malformed Host header")
    return hdr_host


def _build_absolute_http_request(
    proxy: UpstreamProxy,
    dial_host: str,
    target_port: int,
    request: _ParsedHttpRequest,
) -> bytes:
    authority = _http_authority(dial_host, target_port, omit_default_http_port=True)
    lines = [f"{request.method} http://{authority}{request.origin_target} {request.version}"]
    has_host = False
    for line in request.header_lines:
        name, sep, value = line.partition(":")
        key = name.lower() if sep else ""
        if key in request.drop_headers:
            continue
        if key == "host" and value.strip():
            has_host = True
        lines.append(line)
    if not has_host:
        lines.append(f"Host: {authority}")
    lines.append("Connection: close")
    auth = _proxy_auth_header(proxy)
    if auth is not None:
        lines.append(auth)
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


def _inspect_and_rewrite_response_head(
    head: bytes, request_method: str, *, keep_client_open: bool
) -> tuple[bytes, bool, bool]:
    raw_lines = head.split(b"\r\n")
    if not raw_lines or b"\x00" in head or any(b"\r" in line or b"\n" in line for line in raw_lines):
        return head + b"\r\n\r\n", True, False
    status_parts = raw_lines[0].decode("latin-1").split(" ", 2)
    if len(status_parts) < 2 or status_parts[0] not in ("HTTP/1.0", "HTTP/1.1"):
        return head + b"\r\n\r\n", True, False
    version = status_parts[0]
    try:
        status = int(status_parts[1])
    except ValueError:
        return head + b"\r\n\r\n", True, False
    if not 100 <= status <= 599:
        return head + b"\r\n\r\n", True, False
    if 100 <= status < 200 and status != 101:
        return head + b"\r\n\r\n", False, False
    if status == 101 or version != "HTTP/1.1":
        return head + b"\r\n\r\n", True, False
    is_bodyless = request_method == "HEAD" or status in (204, 304)
    content_lengths: list[int] = []
    invalid_cl = False
    transfer_encodings: list[str] = []
    drop_headers: set[str] = set(_DROP_RESPONSE_HOP_HEADERS)
    last_key = ""
    header_entries: list[tuple[str, bytes]] = []
    for raw_line in raw_lines[1:]:
        line = raw_line.decode("latin-1")
        if line.startswith((" ", "\t")):
            if last_key == "connection":
                for raw_token in line.split(","):
                    tok = raw_token.strip().lower()
                    if tok and tok not in _PROTECTED_HEADERS:
                        drop_headers.add(tok)
            header_entries.append((last_key, raw_line))
            continue
        if ":" not in line:
            return head + b"\r\n\r\n", True, False
        name, value = line.split(":", 1)
        key = name.strip().lower()
        val = value.strip()
        last_key = key
        header_entries.append((key, raw_line))
        if key == "connection":
            for raw_token in val.split(","):
                tok = raw_token.strip().lower()
                if tok and tok not in _PROTECTED_HEADERS:
                    drop_headers.add(tok)
        elif key == "content-length":
            if not re.fullmatch(r"[0-9]+", val):
                invalid_cl = True
            else:
                content_lengths.append(int(val))
        elif key == "transfer-encoding":
            tokens = [t.strip().lower() for t in val.split(",") if t.strip()]
            transfer_encodings.extend(tokens)
    if is_bodyless:
        self_delimited = True
    elif transfer_encodings and (content_lengths or invalid_cl):
        self_delimited = False
    elif transfer_encodings:
        self_delimited = transfer_encodings == ["chunked"]
    elif invalid_cl:
        self_delimited = False
    elif content_lengths:
        self_delimited = len(set(content_lengths)) == 1
    else:
        self_delimited = False
    if not self_delimited:
        return head + b"\r\n\r\n", True, False
    out_lines = [raw_lines[0]]
    for key, raw_line in header_entries:
        if key in drop_headers:
            continue
        out_lines.append(raw_line)
    if not keep_client_open:
        out_lines.append(b"Connection: close")
    return b"\r\n".join(out_lines) + b"\r\n\r\n", True, keep_client_open


async def _forward_fixed_body(buf: _BufferedReader, sink: Any, length: int) -> None:
    remaining = length
    while remaining > 0:
        chunk = await buf.read_some(min(remaining, 65536))
        if not chunk:
            raise EOFError("unexpected EOF in HTTP request body")
        sink.write(chunk)
        await sink.drain()
        remaining -= len(chunk)


async def _forward_chunked_body(buf: _BufferedReader, sink: Any, drop_headers: frozenset[str]) -> None:
    while True:
        size_line = await buf.read_line_crlf(_MAX_PROXY_RESPONSE_BYTES)
        raw_size = size_line[:-2]
        if b"\r" in raw_size or b"\n" in raw_size or b"\x00" in raw_size:
            raise OSError("malformed chunk size line")
        size_part = raw_size.split(b";", 1)[0]
        if not re.fullmatch(rb"[0-9a-fA-F]+", size_part):
            raise OSError("malformed chunk size")
        size = int(size_part, 16)
        sink.write(f"{size:x}\r\n".encode("ascii"))
        await sink.drain()
        if size == 0:
            trailer_bytes = 0
            while True:
                trailer = await buf.read_line_crlf(_MAX_PROXY_RESPONSE_BYTES)
                trailer_bytes += len(trailer)
                if trailer_bytes > _MAX_PROXY_RESPONSE_BYTES:
                    raise OSError("chunk trailers too large")
                raw_trailer = trailer[:-2]
                if b"\r" in raw_trailer or b"\n" in raw_trailer or b"\x00" in raw_trailer:
                    raise OSError("malformed chunk trailer")
                if not raw_trailer:
                    sink.write(trailer)
                    await sink.drain()
                    return
                if raw_trailer.startswith((b" ", b"\t")):
                    raise OSError("obs-fold trailer is not allowed")
                if b":" not in raw_trailer:
                    raise OSError("malformed chunk trailer")
                t_name = raw_trailer.split(b":", 1)[0].decode("latin-1")
                if _HTTP_TOKEN_RE.fullmatch(t_name) is None:
                    raise OSError("malformed chunk trailer name")
                t_key = t_name.lower()
                if t_key in _PROTECTED_HEADERS:
                    raise OSError("forbidden chunk trailer header")
                if t_key in drop_headers:
                    continue
                sink.write(trailer)
                await sink.drain()
        await _forward_fixed_body(buf, sink, size)
        crlf = await buf.read_exact(2)
        if crlf != b"\r\n":
            raise OSError("missing CRLF after chunk data")
        sink.write(crlf)
        await sink.drain()


@dataclass(frozen=True)
class _Range:
    first: Any
    last: Any
    octets: tuple[frozenset[int], ...] | None = None


def _as_ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        pass
    v = value.strip()
    try:
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", v):
            n = int(v, 16)
        elif re.fullmatch(r"0[0-7]+", v):
            n = int(v, 8)
        elif v.isdigit():
            n = int(v)
        else:
            return None
        if 0 <= n <= 0xFFFFFFFF:
            return ipaddress.ip_address(n)
    except ValueError:
        return None
    return None


def _strict_ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _octet_values(part: str) -> frozenset[int]:
    if part == "*":
        return _ANY_OCTET
    values: set[int] = set()
    for piece in part.split(","):
        first_text, dash, last_text = piece.partition("-")
        first = int(first_text) if first_text else 0
        last = int(last_text) if last_text else (255 if dash else first)
        if first > last or last > 255:
            raise ValueError(part)
        values.update(range(first, last + 1))
    return frozenset(values)


def _address_range(target: str) -> _Range | None:
    t = (target or "").strip()
    if not t or "://" in t:
        return None
    head, slash, tail = t.partition("/")
    if slash and _strict_ip(head) is not None:
        if tail.isdigit() or _strict_ip(tail) is not None:
            net = ipaddress.ip_network(t, strict=False)
            return _Range(net[0], net[-1])
        digits = re.match(r"\d+", tail)
        if digits and not tail[digits.end():].startswith("/"):
            raise ValueError(t)
        return None
    if slash:
        return None
    first_text, dash, last_text = t.partition("-")
    first, last = _strict_ip(first_text), _strict_ip(last_text) if dash else None
    if first is not None and last is not None:
        if first.version != last.version or first > last:
            raise ValueError(t)
        return _Range(first, last)
    if _OCTET_RANGE_RE.fullmatch(t) and any(c in t for c in "-,*"):
        octets = tuple(_octet_values(part) for part in t.split("."))
        return _Range(
            ipaddress.IPv4Address(".".join(str(min(o)) for o in octets)),
            ipaddress.IPv4Address(".".join(str(max(o)) for o in octets)),
            octets,
        )
    return None


def _entry_range(entry: str) -> _Range | None:
    try:
        return _address_range(entry)
    except ValueError:
        return None


def _bracketed_ipv6(authority: str) -> str:
    m = _BRACKETED_RE.fullmatch(authority)
    if m is None:
        return ""
    try:
        ipaddress.IPv6Address(m.group(1))
    except ValueError:
        return ""
    return m.group(1)


def target_host(target: str) -> str:
    t = (target or "").strip()
    if not t:
        return ""
    if "://" in t:
        try:
            url = urlparse(t)
        except ValueError:
            return ""
        authority = url.netloc.rpartition("@")[2]
        t = _bracketed_ipv6(authority) if "[" in authority else url.hostname or ""
    else:
        t = t.split("/", 1)[0]
        if t.startswith("["):
            t = _bracketed_ipv6(t)
        elif "@" not in t and t.count(":") == 1 and _as_ip(t) is None:
            t = t.split(":", 1)[0]
    return t.lower().rstrip(".")


def _canonical_ip(ip: Any) -> Any:
    if ip is None:
        return None
    mapped = getattr(ip, "ipv4_mapped", None)
    return mapped if mapped is not None else ip


def _loose_ip(host: str) -> Any:
    ip = _as_ip(host)
    if ip is not None:
        return _canonical_ip(ip)
    parts = host.split(".")
    if not 2 <= len(parts) <= 4 or not all(re.fullmatch(r"0x[0-9a-f]+|\d+", p, re.I) for p in parts):
        return None
    try:
        numbers = [
            int(p, 16 if p[:2].lower() == "0x" else 8 if len(p) > 1 and p[0] == "0" else 10)
            for p in parts
        ]
    except ValueError:
        return None
    *leading, last = numbers
    if any(n > 255 for n in leading) or last >= 1 << (8 * (4 - len(leading))):
        return None
    value = last
    for index, number in enumerate(leading):
        value |= number << (8 * (3 - index))
    return ipaddress.IPv4Address(value)


def _canonical_ranges(span: _Range) -> tuple[_Range, ...]:
    if span.first.version == 4:
        return (span,)
    if span.first >= _MAPPED_FIRST and span.last <= _MAPPED_LAST:
        return (_Range(span.first.ipv4_mapped, span.last.ipv4_mapped),)
    if span.first <= _MAPPED_LAST and _MAPPED_FIRST <= span.last:
        lo = max(span.first, _MAPPED_FIRST)
        hi = min(span.last, _MAPPED_LAST)
        return (span, _Range(lo.ipv4_mapped, hi.ipv4_mapped))
    return (span,)


def _interval_intersects_octets(first: Any, last: Any, octets: tuple[frozenset[int], ...]) -> bool:
    lo, hi = first.packed, last.packed

    def exists(idx: int, tight_lo: bool, tight_hi: bool) -> bool:
        if idx == 4 or (not tight_lo and not tight_hi):
            return True
        low = lo[idx] if tight_lo else 0
        high = hi[idx] if tight_hi else 255
        if low > high:
            return False
        allowed = octets[idx]
        if any(low < b < high for b in allowed):
            return True
        if low in allowed and exists(idx + 1, tight_lo, tight_hi and low == high):
            return True
        if high != low and high in allowed and exists(idx + 1, False, tight_hi):
            return True
        return False

    return exists(0, True, True)


def _ranges_intersect(a: _Range, b: _Range) -> bool:
    if a.first.version != b.first.version:
        return False
    if a.octets is not None and b.octets is not None:
        return all(bool(x & y) for x, y in zip(a.octets, b.octets, strict=True))
    if a.octets is not None:
        return _interval_intersects_octets(b.first, b.last, a.octets)
    if b.octets is not None:
        return _interval_intersects_octets(a.first, a.last, b.octets)
    return a.first <= b.last and b.first <= a.last


def _range_overlaps(span: _Range, entry: str) -> bool:
    span_parts = _canonical_ranges(span)
    blocked = _entry_range(entry)
    if blocked is not None:
        blocked_parts = _canonical_ranges(blocked)
        return any(_ranges_intersect(a, b) for a in span_parts for b in blocked_parts)
    eh = target_host(entry)
    eip = _loose_ip(eh) if eh else None
    if eip is None:
        return False
    point = _Range(eip, eip)
    return any(_ranges_intersect(a, point) for a in span_parts)


def is_excluded(target: str, exclusions: list[str] | None) -> bool:
    entries = [s.strip() for s in (exclusions or []) if s and s.strip()]
    if not entries:
        return False
    try:
        span = _address_range(target)
    except ValueError:
        span = None
    if span is not None:
        return any(_range_overlaps(span, entry) for entry in entries)
    host = target_host(target)
    if not host:
        return False
    ip = _loose_ip(host)
    for entry in entries:
        if _entry_range(entry) is not None:
            if ip is not None and _range_overlaps(_Range(ip, ip), entry):
                return True
            continue
        eh = target_host(entry)
        if not eh:
            continue
        eip = _loose_ip(eh)
        if ip is not None and eip is not None and ip == eip:
            return True
        if eh.startswith("*."):
            base = eh[2:]
            if host == base or host.endswith("." + base):
                return True
        elif host == eh or host.endswith("." + eh):
            return True
    return False


def excluded_request_host(url: str, exclusions: list[str] | None) -> str | None:
    raw = (url or "").strip()
    if not raw or "://" not in raw:
        return None
    scheme = raw.split("://", 1)[0].lower()
    if scheme not in _NETWORK_SCHEMES:
        return None
    if not is_excluded(raw, exclusions):
        return None
    return target_host(raw) or raw


def normalize_exclusions(exclusions: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in exclusions or []:
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, prefix=f".{os.path.basename(path)}.", delete=False
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(text)
            tmp.flush()
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def write_exclusions(exclusions: list[str] | None, path: str = EXCLUSIONS_FILE) -> list[str]:
    clean = normalize_exclusions(exclusions)
    _atomic_write_text(path, json.dumps({"exclusions": clean}))
    return clean


def read_exclusions(path: str = EXCLUSIONS_FILE) -> list[str]:
    try:
        with open(path, encoding="utf-8") as fh:
            entries = json.load(fh)["exclusions"]
    except Exception as exc:
        raise ExclusionsUnreadable from exc
    if not isinstance(entries, list) or not all(isinstance(e, str) for e in entries):
        raise ExclusionsUnreadable
    return normalize_exclusions(entries)


class ExclusionStore:
    def __init__(self, path: str = EXCLUSIONS_FILE) -> None:
        self.path = path
        self._key: tuple[int, int, int] | None = None
        self._exclusions: list[str] = []

    def current(self) -> list[str]:
        try:
            st = os.stat(self.path)
        except OSError as exc:
            self._key = None
            raise ExclusionsUnreadable from exc
        key = (st.st_mtime_ns, st.st_ino, st.st_size)
        if key != self._key:
            self._key = None
            self._exclusions = read_exclusions(self.path)
            self._key = key
        return self._exclusions


@dataclass(frozen=True)
class UpstreamProxy:
    scheme: str
    host: str
    port: int
    username: str | None = None
    password: str | None = None
    no_proxy: tuple[str, ...] = ()

    def bypasses(self, host: str) -> bool:
        if not self.no_proxy:
            return False
        name = (host or "").strip().strip("[]").lower().rstrip(".")
        ip = _canonical_ip(_strict_ip(name))
        for raw_entry in self.no_proxy:
            entry = raw_entry.strip().lower()
            if not entry:
                continue
            if entry == "*":
                return True
            if "/" in entry:
                try:
                    net = ipaddress.ip_network(entry, strict=False)
                except ValueError:
                    continue
                if ip is not None and ip.version == net.version and ip in net:
                    return True
                continue
            entry_host = target_host(entry)
            if not entry_host:
                continue
            entry_ip = _strict_ip(entry_host)
            if entry_ip is not None:
                if ip == _canonical_ip(entry_ip):
                    return True
                continue
            base = entry_host.lstrip(".")
            if base and (name == base or name.endswith("." + base)):
                return True
        return False


def upstream_proxy_from_env(environ: Mapping[str, str] | None = None) -> UpstreamProxy | None:
    env = os.environ if environ is None else environ
    raw = ""
    for key in _UPSTREAM_ENV_ORDER:
        value = (env.get(key) or "").strip()
        if value:
            raw = value
            break
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _UPSTREAM_DEFAULT_PORTS:
        raise ValueError(f"unsupported upstream proxy scheme: {scheme or 'empty'}")
    host = (parsed.hostname or "").strip()
    if not host:
        raise ValueError("upstream proxy URL is missing a host")
    port = parsed.port if parsed.port is not None else _UPSTREAM_DEFAULT_PORTS[scheme]
    username = unquote(parsed.username) if parsed.username is not None else None
    password = unquote(parsed.password) if parsed.password is not None else None
    raw_no_proxy = ""
    for key in NO_PROXY_VARIABLES:
        value = (env.get(key) or "").strip()
        if value:
            raw_no_proxy = value
            break
    no_proxy = tuple(part.strip() for part in raw_no_proxy.split(",") if part.strip())
    return UpstreamProxy(
        scheme=scheme,
        host=host,
        port=port,
        username=username,
        password=password,
        no_proxy=no_proxy,
    )


async def resolve_host(host: str) -> list[str]:
    ip = _loose_ip(host)
    if ip is not None:
        return [str(ip)]
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]).split("%", 1)[0] for info in infos))


def _names_addresses(exclusions: list[str]) -> bool:
    return any(_entry_range(e) is not None or _loose_ip(target_host(e)) is not None for e in exclusions)


def excluded_address(addresses: list[str], exclusions: list[str]) -> str | None:
    return next((ip for ip in addresses if is_excluded(ip, exclusions)), None)


def read_blocked_state(path: str = BLOCKED_FILE) -> tuple[int, list[dict[str, Any]]]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return 0, []
    if not isinstance(data, dict):
        return 0, []
    seq = data.get("seq")
    entries = data.get("entries")
    return (
        int(seq) if isinstance(seq, int) else 0,
        [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else [],
    )


class BlockedLog:
    def __init__(self, path: str = BLOCKED_FILE, maxlen: int = BLOCKED_BUFFER) -> None:
        self.path = path
        seq, existing = read_blocked_state(path)
        self.seq = seq
        self.entries: deque[dict[str, Any]] = deque(existing[-maxlen:], maxlen=maxlen)

    def record(
        self,
        *,
        url: str,
        host: str,
        resource_type: str = "",
        frame_id: str = "",
        is_navigation: bool = False,
        unreadable: bool = False,
    ) -> dict[str, Any]:
        self.seq += 1
        entry = {
            "seq": self.seq,
            "ts": round(time.time(), 3),
            "url": url[:500],
            "host": host,
            "resource_type": resource_type,
            "frame_id": frame_id,
            "is_navigation": bool(is_navigation),
            **({"unreadable": True} if unreadable else {}),
        }
        self.entries.append(entry)
        _atomic_write_text(self.path, json.dumps({"seq": self.seq, "entries": list(self.entries)}))
        return entry


def blocked_error(entry: dict[str, Any]) -> dict[str, Any]:
    host = str(entry.get("host") or "")
    url = str(entry.get("url") or "")
    if entry.get("unreadable"):
        return {"ok": False, "error": UNREADABLE}
    return {
        "ok": False,
        "blocked_exclusion": True,
        "excluded_host": host,
        "excluded_url": url[:500],
        "error": f"request blocked: {host} is excluded ({url[:200]}); do not touch excluded hosts",
    }


class ExclusionGuard:
    def __init__(
        self,
        cdp: Any,
        *,
        exclusions_path: str = EXCLUSIONS_FILE,
        blocked_path: str = BLOCKED_FILE,
        ready_path: str = GUARD_READY_FILE,
        on_blocked: Callable[[dict[str, Any]], None] | None = None,
        resolve: Callable[[str], Awaitable[list[str]]] | None = None,
    ) -> None:
        self.cdp = cdp
        self.store = ExclusionStore(exclusions_path)
        self.blocked = BlockedLog(blocked_path)
        self.ready_path = ready_path
        self.on_blocked = on_blocked
        self.resolve = resolve
        self.top_level_targets: set[str] = set()
        self._addresses: dict[str, tuple[float, list[str]]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()

    def _on_target_event(self, params: dict[str, Any]) -> None:
        info = params.get("targetInfo") or {}
        tid = info.get("targetId")
        if not tid:
            return
        if info.get("type") == "page":
            self.top_level_targets.add(str(tid))
        else:
            self.top_level_targets.discard(str(tid))

    def _on_target_destroyed(self, params: dict[str, Any]) -> None:
        tid = params.get("targetId")
        if tid:
            self.top_level_targets.discard(str(tid))

    def _on_request_paused(self, params: dict[str, Any]) -> None:
        task = asyncio.create_task(self.handle_paused(params))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def start(self) -> None:
        self.cdp.on("Target.targetCreated", self._on_target_event)
        self.cdp.on("Target.targetInfoChanged", self._on_target_event)
        self.cdp.on("Target.targetDestroyed", self._on_target_destroyed)
        self.cdp.on("Fetch.requestPaused", self._on_request_paused)
        try:
            await self.cdp.send("Target.setDiscoverTargets", {"discover": True})
            targets = await self.cdp.send("Target.getTargets")
            for info in (targets or {}).get("targetInfos") or []:
                if info.get("type") == "page" and info.get("targetId"):
                    self.top_level_targets.add(str(info["targetId"]))
        except Exception:
            pass
        await self.cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]})
        _atomic_write_text(self.ready_path, f"{os.getpid()}\n")

    async def _lookup(self, host: str) -> list[str]:
        now = time.monotonic()
        cached = self._addresses.get(host)
        if cached is not None and now - cached[0] < ADDRESS_TTL_SECONDS:
            return cached[1]
        try:
            found = await self.resolve(host) if self.resolve is not None else []
        except (OSError, UnicodeError):
            found = []
        if len(self._addresses) > BLOCKED_BUFFER:
            self._addresses.clear()
        self._addresses[host] = (now, found)
        return found

    async def _excluded_host(self, url: str) -> str | None:
        exclusions = self.store.current()
        host = excluded_request_host(url, exclusions)
        if host is not None:
            return host
        if self.resolve is None or not _names_addresses(exclusions):
            return None
        name = target_host(url) if url.split("://", 1)[0].lower() in _NETWORK_SCHEMES else ""
        if not name:
            return None
        address = excluded_address(await self._lookup(name), exclusions)
        return f"{name} ({address})" if address is not None else None

    async def handle_paused(self, params: dict[str, Any]) -> bool:
        request_id = params.get("requestId")
        if not request_id:
            return True
        request = params.get("request") or {}
        url = str(request.get("url") or "")
        resource_type = str(params.get("resourceType") or "")
        frame_id = str(params.get("frameId") or "")
        unreadable = False
        try:
            host = await self._excluded_host(url)
        except ExclusionsUnreadable:
            unreadable = True
            host = target_host(url) or url[:200]
        if host is not None:
            is_navigation = resource_type == "Document" and (
                not frame_id or not self.top_level_targets or frame_id in self.top_level_targets
            )
            # Record before failing so rc-browser never races against ERR_BLOCKED_BY_CLIENT.
            entry = self.blocked.record(
                url=url,
                host=host,
                resource_type=resource_type,
                frame_id=frame_id,
                is_navigation=is_navigation,
                unreadable=unreadable,
            )
            if self.on_blocked is not None:
                try:
                    self.on_blocked(entry)
                except Exception:
                    pass
            try:
                await self.cdp.send(
                    "Fetch.failRequest",
                    {"requestId": request_id, "errorReason": "BlockedByClient"},
                )
            except Exception:
                pass
            return False
        try:
            await self.cdp.send("Fetch.continueRequest", {"requestId": request_id})
        except Exception:
            pass
        return True

    def cleanup(self) -> None:
        try:
            os.unlink(self.ready_path)
        except OSError:
            pass


class ExclusionProxy:
    """Loopback SOCKS5 server that Chromium sends every connection through. It covers what request
    interception does not see: WebSockets, preconnects and names that resolve to an excluded address."""

    def __init__(
        self,
        store: ExclusionStore,
        blocked: BlockedLog,
        *,
        resolve: Callable[[str], Awaitable[list[str]]] = resolve_host,
        connect: Callable[..., Awaitable[tuple[Any, Any]]] = asyncio.open_connection,
        upstream: UpstreamProxy | None = None,
    ) -> None:
        self.store = store
        self.blocked = blocked
        self.resolve = resolve
        self.connect = connect
        self.upstream = upstream
        self.tunnels: dict[asyncio.Task[Any], tuple[str, str]] = {}

    async def start(self, host: str = PROXY_HOST, port: int = PROXY_PORT) -> Any:
        return await asyncio.start_server(self.handle, host, port)

    def _refuse_reason(self, host: str, addresses: list[str]) -> tuple[str, bool] | None:
        try:
            exclusions = self.store.current()
        except ExclusionsUnreadable:
            return host, True
        if is_excluded(host, exclusions):
            return host, False
        address = excluded_address(addresses, exclusions)
        return (f"{host} ({address})", False) if address is not None else None

    def _needs_address(self, host: str) -> bool:
        try:
            return _loose_ip(host) is not None or _names_addresses(self.store.current())
        except ExclusionsUnreadable:
            return True

    def close_excluded(self) -> None:
        for task, (host, address) in list(self.tunnels.items()):
            if self._refuse_reason(host, [address] if address else []) is not None:
                task.cancel()
            elif not address and self._needs_address(host):
                task.cancel()

    async def handle(self, reader: Any, writer: Any) -> None:
        upstream = None
        try:
            target = await asyncio.wait_for(self._read_target(reader, writer), CONNECT_SECONDS)
            if target is None:
                return
            host, port = target
            if self._use_http_upstream_peek(host, port):
                await self._handle_http_upstream(host, port, reader, writer)
                return
            code, address, streams = await self._connect(host, port)
            writer.write(bytes([5, code, 0, 1, 0, 0, 0, 0, 0, 0]))
            await writer.drain()
            if streams is None:
                return
            up_reader, upstream = streams
            await self._relay(host, address, (reader, writer), (up_reader, upstream))
        except (OSError, EOFError, TimeoutError):
            pass
        finally:
            for stream in (writer, upstream):
                if stream is not None:
                    stream.close()

    def _names_addresses_active(self) -> bool:
        try:
            return _names_addresses(self.store.current())
        except ExclusionsUnreadable:
            return True

    def _use_http_upstream_peek(self, host: str, port: int) -> bool:
        return (
            self.upstream is not None
            and not self.upstream.bypasses(host)
            and self.upstream.scheme in ("http", "https")
            and port != 443
            and port not in _SERVER_FIRST_PORTS
            and not self._names_addresses_active()
        )

    def _log_upstream_error(self, host: str, port: int, exc: BaseException) -> None:
        assert self.upstream is not None
        reason = str(exc) or type(exc).__name__
        print(
            f"egress proxy {self.upstream.host}:{self.upstream.port} could not reach {host}:{port}: {reason}",
            file=sys.stderr,
        )

    async def _resolve_and_check(self, host: str, port: int, *, direct: bool) -> tuple[int, list[str]]:
        addresses: list[str] = []
        refused = self._refuse_reason(host, [])
        if refused is None and (direct or self._needs_address(host)):
            try:
                addresses = await self.resolve(host)
            except (OSError, UnicodeError):
                addresses = []
            if addresses:
                refused = self._refuse_reason(host, addresses)
            elif direct:
                return 4, []
            else:
                refused = (host, False)
        if refused is not None:
            label, unreadable = refused
            self.blocked.record(url=f"{host}:{port}", host=label, resource_type="Connection", unreadable=unreadable)
            return 2, []
        return 0, addresses

    async def _read_client_opening(self, reader: Any, buf: bytearray | None = None) -> tuple[bytes, bool] | None:
        if buf is None:
            buf = bytearray()
        while True:
            chunk = await reader.read(4096)
            if not chunk:
                if not buf:
                    return None
                return (bytes(buf), False) if not _could_be_plain_http(bytes(buf)) else None
            buf.extend(chunk)
            if not _could_be_plain_http(bytes(buf)):
                return bytes(buf), False
            sep = buf.find(b"\r\n\r\n")
            if sep != -1:
                if sep > _MAX_PROXY_RESPONSE_BYTES:
                    raise OSError("HTTP request header too large")
                return bytes(buf), True
            if len(buf) > _MAX_PROXY_RESPONSE_BYTES:
                raise OSError("HTTP request header too large")

    async def _read_opening_tracked(
        self, host: str, address: str, reader: Any, *, allow_connect_on_idle: bool = False
    ) -> tuple[bytes, bool] | None:
        buf = bytearray()
        task = asyncio.create_task(asyncio.wait_for(self._read_client_opening(reader, buf), CONNECT_SECONDS))
        self.tunnels[task] = (host, address)
        self.close_excluded()
        try:
            await asyncio.wait({task})
        finally:
            task.cancel()
            self.tunnels.pop(task, None)
        if task.cancelled():
            return None
        try:
            return task.result()
        except TimeoutError:
            if allow_connect_on_idle and not buf:
                return b"", False
            raise

    def _origin_target(self, target: str, expected_host: str, expected_port: int) -> str | None:
        if any(ch in target for ch in ("\r", "\n", "\t", "\x00")):
            raise OSError("invalid HTTP request target")
        if target.startswith("/"):
            return target
        if not target.lower().startswith("http://"):
            return None
        rest = target[7:]
        positions = [i for i in (rest.find("/"), rest.find("?")) if i != -1]
        split_at = min(positions) if positions else len(rest)
        authority_part = rest[:split_at]
        tail = rest[split_at:]
        if not tail:
            origin_target = "/"
        elif tail.startswith("?"):
            origin_target = "/" + tail
        else:
            origin_target = tail
        if "@" in authority_part:
            raise OSError("invalid HTTP request target")
        req_host = target_host(authority_part)
        if not req_host:
            raise OSError("invalid HTTP request target")
        try:
            parsed = urlparse(target)
            req_port = parsed.port if parsed.port is not None else 80
        except ValueError as exc:
            raise OSError("invalid HTTP request target") from exc
        refused = self._refuse_reason(req_host, [])
        if refused is not None:
            label, unreadable = refused
            raise _BlockedRequest(f"{req_host}:{req_port}", label, unreadable)
        if req_host != expected_host.lower().rstrip(".") or req_port != expected_port:
            raise OSError("HTTP request target does not match tunnel destination")
        return origin_target

    def _parse_plain_http_head(
        self, head: bytes, host: str, port: int
    ) -> _ParsedHttpRequest | None:
        if b"\x00" in head:
            raise OSError("malformed HTTP request header")
        raw_lines = head.split(b"\r\n")
        if not raw_lines or any(b"\r" in line or b"\n" in line for line in raw_lines):
            raise OSError("malformed HTTP request header")
        parts = raw_lines[0].decode("latin-1").split(" ")
        if len(parts) != 3:
            return None
        method, target, version = parts
        if method not in _PLAIN_HTTP_METHODS or version not in ("HTTP/1.0", "HTTP/1.1"):
            return None
        header_lines = [line.decode("latin-1") for line in raw_lines[1:]]
        host_headers: list[str] = []
        host_count = 0
        drop_headers: set[str] = set(_STRIP_HOP_HEADERS)
        content_lengths: list[int] = []
        transfer_encodings: list[str] = []
        is_upgrade = False
        for line in header_lines:
            if line.startswith((" ", "\t")):
                raise OSError("obs-fold header is not allowed")
            if ":" not in line:
                raise OSError("malformed HTTP request header")
            name, value = line.split(":", 1)
            if _HTTP_TOKEN_RE.fullmatch(name) is None:
                raise OSError("malformed HTTP header name")
            if any(ord(ch) < 0x20 and ch != "\t" or ord(ch) == 0x7F for ch in value):
                raise OSError("malformed HTTP header value")
            key = name.lower()
            val = value.strip()
            if key == "host":
                host_count += 1
                host_headers.append(_validate_host_header(val))
            elif key == "upgrade":
                is_upgrade = True
            elif key == "connection":
                for raw_token in val.split(","):
                    tok = raw_token.strip().lower()
                    if not tok:
                        continue
                    if _HTTP_TOKEN_RE.fullmatch(tok) is None:
                        raise OSError("malformed Connection header token")
                    if tok in _PROTECTED_HEADERS:
                        raise OSError("forbidden Connection header token")
                    if tok == "upgrade":
                        is_upgrade = True
                    drop_headers.add(tok)
            elif key == "content-length":
                if not re.fullmatch(r"[0-9]+", val):
                    raise OSError("malformed Content-Length header")
                content_lengths.append(int(val))
            elif key == "transfer-encoding":
                tokens = [t.strip().lower() for t in val.split(",")]
                if not tokens or any(_HTTP_TOKEN_RE.fullmatch(t) is None for t in tokens):
                    raise OSError("malformed Transfer-Encoding header")
                transfer_encodings.extend(tokens)
        for hdr_host in host_headers:
            refused = self._refuse_reason(hdr_host, [])
            if refused is not None:
                label, unreadable = refused
                raise _BlockedRequest(f"{hdr_host}:{port}", label, unreadable)
        if host_count > 1:
            raise OSError("duplicate Host header")
        if transfer_encodings and content_lengths:
            raise OSError("conflicting Transfer-Encoding and Content-Length headers")
        if transfer_encodings:
            if transfer_encodings != ["chunked"]:
                raise OSError("unsupported Transfer-Encoding header")
            body_mode = "chunked"
            content_length = 0
        elif content_lengths:
            if len(content_lengths) > 1:
                raise OSError("duplicate Content-Length header")
            body_mode = "length"
            content_length = content_lengths[0]
        else:
            body_mode = "none"
            content_length = 0
        origin_target = self._origin_target(target, host, port)
        if origin_target is None or is_upgrade:
            return None
        return _ParsedHttpRequest(
            method=method,
            origin_target=origin_target,
            version=version,
            header_lines=header_lines,
            drop_headers=frozenset(drop_headers),
            body_mode=body_mode,
            content_length=content_length,
        )

    async def _forward_http_exchange(
        self,
        host: str,
        address: str,
        buf: _BufferedReader,
        client_writer: Any,
        up_reader: Any,
        up_writer: Any,
        request: _ParsedHttpRequest,
    ) -> bool:
        body_done = False
        self_delimited = False

        async def send_body() -> None:
            nonlocal body_done
            if request.body_mode == "length":
                await _forward_fixed_body(buf, up_writer, request.content_length)
            elif request.body_mode == "chunked":
                await _forward_chunked_body(buf, up_writer, request.drop_headers)
            body_done = True

        async def pump_response() -> None:
            nonlocal self_delimited
            resp_buf = _BufferedReader(up_reader)
            while True:
                head = await resp_buf.read_http_head(_MAX_PROXY_RESPONSE_BYTES)
                if head is None:
                    break
                rewritten, is_final, is_self_delimited = _inspect_and_rewrite_response_head(
                    head, request.method, keep_client_open=(body_done and buf.has_buffered())
                )
                client_writer.write(rewritten)
                await client_writer.drain()
                if is_final:
                    self_delimited = is_self_delimited
                    break
            while data := await resp_buf.read_some(65536):
                client_writer.write(data)
                await client_writer.drain()

        async def both() -> None:
            if request.body_mode == "none":
                nonlocal body_done
                body_done = True
                await pump_response()
                return
            body_task = asyncio.create_task(send_body())
            resp_task = asyncio.create_task(pump_response())
            try:
                await asyncio.wait({body_task, resp_task}, return_when=asyncio.FIRST_COMPLETED)
                if resp_task.done():
                    if not body_task.done():
                        body_task.cancel()
                        try:
                            await body_task
                        except BaseException:
                            pass
                    resp_task.result()
                    return
                body_task.result()
                await resp_task
            finally:
                for t in (body_task, resp_task):
                    if not t.done():
                        t.cancel()
                await asyncio.gather(body_task, resp_task, return_exceptions=True)

        task = asyncio.create_task(both())
        self.tunnels[task] = (host, address)
        self.close_excluded()
        try:
            await asyncio.wait({task})
        finally:
            task.cancel()
            self.tunnels.pop(task, None)
        if task.cancelled():
            return False
        task.result()
        return body_done and self_delimited

    async def _serve_plain_http_requests(
        self,
        host: str,
        port: int,
        tracked_address: str,
        buf: _BufferedReader,
        writer: Any,
        first_request: _ParsedHttpRequest,
    ) -> None:
        assert self.upstream is not None
        request: _ParsedHttpRequest | None = first_request
        while request is not None:
            if self._names_addresses_active():
                code, _ = await self._resolve_and_check(host, port, direct=False)
                if code != 0:
                    return
                return
            refused = self._refuse_reason(host, [tracked_address] if tracked_address else [])
            if refused is not None:
                label, unreadable = refused
                self.blocked.record(
                    url=f"{host}:{port}", host=label, resource_type="Connection", unreadable=unreadable
                )
                return
            payload = _build_absolute_http_request(self.upstream, host, port, request)
            try:
                streams = await self._attempt(
                    host,
                    tracked_address,
                    lambda _d, _p, p=payload: self._send_upstream_http(host, port, tracked_address, p),
                    host,
                    port,
                )
            except (OSError, TimeoutError, EOFError, ValueError) as exc:
                self._log_upstream_error(host, port, exc)
                return
            if streams is None:
                return
            up_reader, upstream = streams
            try:
                ok = await self._forward_http_exchange(
                    host, tracked_address, buf, writer, up_reader, upstream, request
                )
            finally:
                upstream.close()
            if not ok or not buf.has_buffered():
                return
            next_head = await asyncio.wait_for(buf.read_http_head(_MAX_PROXY_RESPONSE_BYTES), CONNECT_SECONDS)
            if next_head is None:
                return
            try:
                request = self._parse_plain_http_head(next_head, host, port)
            except _BlockedRequest as exc:
                self.blocked.record(
                    url=exc.target_url, host=exc.host, resource_type="Connection", unreadable=exc.unreadable
                )
                return

    async def _handle_http_upstream(self, host: str, port: int, reader: Any, writer: Any) -> None:
        upstream = None
        try:
            code, addresses = await self._resolve_and_check(host, port, direct=False)
            writer.write(bytes([5, code, 0, 1, 0, 0, 0, 0, 0, 0]))
            await writer.drain()
            if code != 0:
                return
            ip = _loose_ip(host)
            tracked_address = str(ip) if ip is not None else (addresses[0] if len(addresses) == 1 else "")
            opening = await self._read_opening_tracked(
                host, tracked_address, reader, allow_connect_on_idle=(port != 80)
            )
            if opening is None:
                return
            raw, has_header_end = opening
            if self._names_addresses_active():
                code, addresses = await self._resolve_and_check(host, port, direct=False)
                if code != 0:
                    return
                parsed = None
                buf = None
            else:
                refused = self._refuse_reason(host, [tracked_address] if tracked_address else [])
                if refused is not None:
                    label, unreadable = refused
                    self.blocked.record(
                        url=f"{host}:{port}", host=label, resource_type="Connection", unreadable=unreadable
                    )
                    return
                parsed = None
                buf = None
                if has_header_end:
                    buf = _BufferedReader(reader, raw)
                    head = await buf.read_http_head(_MAX_PROXY_RESPONSE_BYTES)
                    assert head is not None
                    try:
                        parsed = self._parse_plain_http_head(head, host, port)
                    except _BlockedRequest as exc:
                        self.blocked.record(
                            url=exc.target_url, host=exc.host, resource_type="Connection", unreadable=exc.unreadable
                        )
                        return
            if parsed is not None and buf is not None:
                await self._serve_plain_http_requests(host, port, tracked_address, buf, writer, parsed)
                return
            candidates = [(address, address) for address in addresses] if addresses else [(host, "")]
            for dial_host, recorded_address in candidates:
                try:
                    streams = await self._attempt(
                        host, recorded_address, self._connect_via_upstream, dial_host, port
                    )
                except (OSError, TimeoutError, EOFError, ValueError) as exc:
                    self._log_upstream_error(host, port, exc)
                    continue
                if streams is None:
                    return
                up_reader, upstream = streams
                if self._refuse_reason(host, [recorded_address] if recorded_address else []) is not None:
                    return
                if raw:
                    upstream.write(raw)
                    await upstream.drain()
                await self._relay(host, recorded_address, (reader, writer), (up_reader, upstream))
                return
        finally:
            if upstream is not None:
                upstream.close()

    async def _read_target(self, reader: Any, writer: Any) -> tuple[str, int] | None:
        version, count = await reader.readexactly(2)
        methods = await reader.readexactly(count)
        if version != 5 or 0 not in methods:
            return None
        writer.write(b"\x05\x00")
        await writer.drain()
        version, command, _, kind = await reader.readexactly(4)
        if version != 5 or command != 1:
            return None
        if kind == 3:
            host = (await reader.readexactly((await reader.readexactly(1))[0])).decode("ascii")
        elif kind in (1, 4):
            host = str(ipaddress.ip_address(await reader.readexactly(4 if kind == 1 else 16)))
        else:
            return None
        if _SOCKS_HOST_RE.fullmatch(host) is None:
            return None
        return host.strip("[]"), int.from_bytes(await reader.readexactly(2), "big")

    async def _connect(self, host: str, port: int) -> tuple[int, str, tuple[Any, Any] | None]:
        direct = self.upstream is None or self.upstream.bypasses(host)
        code, addresses = await self._resolve_and_check(host, port, direct=direct)
        if code != 0:
            return code, "", None
        if direct:
            for address in addresses:
                try:
                    streams = await self._attempt(host, address, self.connect, address, port)
                except (OSError, TimeoutError):
                    continue
                return (0, address, streams) if streams is not None else (2, "", None)
            return 5, "", None
        candidates = [(address, address) for address in addresses] if addresses else [(host, "")]
        for dial_host, recorded_address in candidates:
            try:
                streams = await self._attempt(host, recorded_address, self._connect_via_upstream, dial_host, port)
            except (OSError, TimeoutError, EOFError, ValueError) as exc:
                self._log_upstream_error(host, port, exc)
                continue
            return (0, recorded_address, streams) if streams is not None else (2, "", None)
        return 5, "", None

    async def _attempt(
        self,
        host: str,
        address: str,
        connect: Callable[..., Awaitable[tuple[Any, Any]]],
        dial_host: str,
        port: int,
    ) -> tuple[Any, Any] | None:
        async def dial() -> tuple[Any, Any]:
            return await asyncio.wait_for(connect(dial_host, port), CONNECT_SECONDS)

        task = asyncio.create_task(dial())
        self.tunnels[task] = (host, address)
        self.close_excluded()
        try:
            await asyncio.wait({task})
        finally:
            task.cancel()
            self.tunnels.pop(task, None)
        return None if task.cancelled() else task.result()

    async def _open_upstream(self) -> tuple[Any, Any]:
        proxy = self.upstream
        assert proxy is not None
        if proxy.scheme == "https":
            return await self.connect(proxy.host, proxy.port, ssl=True)
        return await self.connect(proxy.host, proxy.port)

    async def _send_upstream_http(
        self, host: str, port: int, address: str, payload: bytes
    ) -> tuple[Any, Any] | None:
        reader, writer = await self._open_upstream()
        try:
            refused = self._refuse_reason(host, [address] if address else [])
            if refused is not None:
                label, unreadable = refused
                self.blocked.record(
                    url=f"{host}:{port}", host=label, resource_type="Connection", unreadable=unreadable
                )
                writer.close()
                return None
            if self._names_addresses_active():
                await self._resolve_and_check(host, port, direct=False)
                writer.close()
                return None
            writer.write(payload)
            await writer.drain()
        except BaseException:
            writer.close()
            raise
        return reader, writer

    async def _connect_via_upstream(self, target_host: str, target_port: int) -> tuple[Any, Any]:
        proxy = self.upstream
        assert proxy is not None
        reader, writer = await self._open_upstream()
        try:
            if proxy.scheme in ("http", "https"):
                await self._handshake_http_connect(reader, writer, proxy, target_host, target_port)
            else:
                await self._handshake_socks5(reader, writer, proxy, target_host, target_port)
        except BaseException:
            writer.close()
            raise
        return reader, writer

    async def _handshake_http_connect(
        self,
        reader: Any,
        writer: Any,
        proxy: UpstreamProxy,
        target_host: str,
        target_port: int,
    ) -> None:
        authority = _http_authority(target_host, target_port)
        lines = [f"CONNECT {authority} HTTP/1.1", f"Host: {authority}"]
        auth = _proxy_auth_header(proxy)
        if auth is not None:
            lines.append(auth)
        payload = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
        writer.write(payload)
        await writer.drain()
        header = bytearray()
        while True:
            line = await reader.readline()
            if not line:
                raise OSError("upstream proxy closed connection during CONNECT")
            header.extend(line)
            if len(header) > _MAX_PROXY_RESPONSE_BYTES:
                raise OSError("upstream proxy response header too large")
            if line in (b"\r\n", b"\n"):
                break
        status_line = bytes(header).split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or not parts[0].startswith("HTTP/1."):
            raise OSError("malformed upstream proxy response")
        try:
            status = int(parts[1])
        except ValueError as exc:
            raise OSError("malformed upstream proxy status code") from exc
        if not 200 <= status < 300:
            raise OSError(f"upstream proxy refused CONNECT with status {status}")

    async def _handshake_socks5(
        self,
        reader: Any,
        writer: Any,
        proxy: UpstreamProxy,
        target_host: str,
        target_port: int,
    ) -> None:
        methods = b"\x00\x02" if proxy.username is not None else b"\x00"
        writer.write(bytes([5, len(methods)]) + methods)
        await writer.drain()
        ver, method = await reader.readexactly(2)
        if ver != 5:
            raise OSError("unexpected SOCKS version from upstream proxy")
        if method == 2:
            if proxy.username is None:
                raise OSError("upstream SOCKS5 proxy requested credentials")
            user_bytes = proxy.username.encode("utf-8")
            pass_bytes = (proxy.password or "").encode("utf-8")
            if len(user_bytes) > 255 or len(pass_bytes) > 255:
                raise OSError("upstream SOCKS5 credentials too long")
            writer.write(
                bytes([1, len(user_bytes)]) + user_bytes + bytes([len(pass_bytes)]) + pass_bytes
            )
            await writer.drain()
            subver, status = await reader.readexactly(2)
            if subver != 1 or status != 0:
                raise OSError("upstream SOCKS5 proxy rejected credentials")
        elif method != 0:
            raise OSError("upstream SOCKS5 proxy rejected auth methods")
        ip = _strict_ip(target_host)
        if ip is not None:
            atyp = 1 if ip.version == 4 else 4
            addr_payload = bytes([atyp]) + ip.packed
        else:
            host_bytes = target_host.encode("ascii")
            if len(host_bytes) > 255:
                raise OSError("target hostname too long for SOCKS5")
            addr_payload = bytes([3, len(host_bytes)]) + host_bytes
        writer.write(b"\x05\x01\x00" + addr_payload + target_port.to_bytes(2, "big"))
        await writer.drain()
        ver, rep, _, atyp = await reader.readexactly(4)
        if ver != 5 or rep != 0:
            raise OSError(f"upstream SOCKS5 proxy refused CONNECT (reply {rep})")
        if atyp == 1:
            await reader.readexactly(6)
        elif atyp == 4:
            await reader.readexactly(18)
        elif atyp == 3:
            domain_len = (await reader.readexactly(1))[0]
            await reader.readexactly(domain_len + 2)
        else:
            raise OSError("unknown SOCKS5 address type from upstream proxy")

    async def _relay(self, host: str, address: str, client: tuple[Any, Any], server: tuple[Any, Any]) -> None:
        async def pump(source: Any, sink: Any) -> None:
            while data := await source.read(65536):
                sink.write(data)
                await sink.drain()
            if sink.can_write_eof():
                sink.write_eof()

        async def both() -> None:
            async with asyncio.TaskGroup() as group:
                group.create_task(pump(client[0], server[1]))
                group.create_task(pump(server[0], client[1]))

        task = asyncio.create_task(both())
        self.tunnels[task] = (host, address)
        self.close_excluded()
        try:
            await asyncio.wait({task})
        finally:
            task.cancel()
            self.tunnels.pop(task, None)
        if not task.cancelled():
            task.exception()
