from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import tempfile
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

EXCLUSIONS_FILE = "/tmp/rc-browser-exclusions.json"
GUARD_READY_FILE = "/tmp/rc-browser-guard.ready"
BLOCKED_FILE = "/tmp/rc-browser-blocked.json"
BLOCKED_BUFFER = 200

_NETWORK_SCHEMES = frozenset({"http", "https", "ws", "wss", "ftp"})
_BRACKETED_RE = re.compile(r"\[([^\[\]]+)\](?::\d*)?")
_OCTET_PIECE = r"(?:\d{1,3}-\d{0,3}|-\d{0,3}|\d{1,3})"
_OCTET = rf"(?:{_OCTET_PIECE}(?:,{_OCTET_PIECE})*|\*)"
_OCTET_RANGE_RE = re.compile(rf"(?:{_OCTET}\.){{3}}{_OCTET}")
_ANY_OCTET = frozenset(range(256))
_MAPPED_FIRST = ipaddress.IPv6Address("::ffff:0.0.0.0")
_MAPPED_LAST = ipaddress.IPv6Address("::ffff:255.255.255.255")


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
            data = json.load(fh)
    except FileNotFoundError:
        return []
    except Exception:
        return []
    if isinstance(data, dict):
        data = data.get("exclusions", [])
    if not isinstance(data, list):
        return []
    return normalize_exclusions(data)


class ExclusionStore:
    def __init__(self, path: str = EXCLUSIONS_FILE) -> None:
        self.path = path
        self._key: tuple[int, int, int] | None = None
        self._exclusions: list[str] = []

    def current(self) -> list[str]:
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            self._key = None
            self._exclusions = []
            return self._exclusions
        except OSError:
            return self._exclusions
        key = (st.st_mtime_ns, st.st_ino, st.st_size)
        if key != self._key:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    data = data.get("exclusions", [])
                if isinstance(data, list):
                    self._exclusions = normalize_exclusions(data)
                    self._key = key
            except Exception:
                pass
        return self._exclusions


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
        }
        self.entries.append(entry)
        _atomic_write_text(self.path, json.dumps({"seq": self.seq, "entries": list(self.entries)}))
        return entry


def blocked_error(entry: dict[str, Any]) -> dict[str, Any]:
    host = str(entry.get("host") or "")
    url = str(entry.get("url") or "")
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
    ) -> None:
        self.cdp = cdp
        self.store = ExclusionStore(exclusions_path)
        self.blocked = BlockedLog(blocked_path)
        self.ready_path = ready_path
        self.on_blocked = on_blocked
        self.top_level_targets: set[str] = set()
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

    async def handle_paused(self, params: dict[str, Any]) -> bool:
        request_id = params.get("requestId")
        if not request_id:
            return True
        request = params.get("request") or {}
        url = str(request.get("url") or "")
        resource_type = str(params.get("resourceType") or "")
        frame_id = str(params.get("frameId") or "")
        host = excluded_request_host(url, self.store.current())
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
