"""In-scope validation and a destructive-command denylist, enforced in code at the
tool boundary so a hallucinated or injected target can't be scanned/exploited and
an obviously destructive command can't run. Pure and unit-testable."""

from __future__ import annotations

import ipaddress
import re
import shlex
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlparse


def _as_ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        pass
    # decimal / hex / octal integer forms (e.g. 2130706433, 0x7f000001, 017700000001)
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


_BRACKETED_RE = re.compile(r"\[([^\[\]]+)\](?::\d*)?")


def _strict_ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


_OCTET_PIECE = r"(?:\d{1,3}-\d{0,3}|-\d{0,3}|\d{1,3})"
_OCTET = rf"(?:{_OCTET_PIECE}(?:,{_OCTET_PIECE})*|\*)"
_OCTET_RANGE_RE = re.compile(rf"(?:{_OCTET}\.){{3}}{_OCTET}")
_ANY_OCTET = frozenset(range(256))


@dataclass(frozen=True)
class _Range:
    first: Any
    last: Any
    octets: tuple[frozenset[int], ...] | None = None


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
    """A target written as a range: a network (10.0.0.0/24, 10.0.0.0/255.255.255.0),
    two addresses (10.0.0.1-10.0.0.9) or nmap octet ranges (10.0.0.1-50, 10.0.0.1-,
    10.0.*.1,5). None when the target is not a range. Raises ValueError for an
    address followed by something that is neither a prefix nor a path, so the
    caller can refuse it."""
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
        return _Range(ipaddress.IPv4Address(".".join(str(min(o)) for o in octets)),
                      ipaddress.IPv4Address(".".join(str(max(o)) for o in octets)), octets)
    return None


def _entry_range(entry: str) -> _Range | None:
    try:
        return _address_range(entry)
    except ValueError:
        return None


def _octet_box(span: _Range) -> tuple[frozenset[int], ...] | None:
    if span.octets is not None:
        return span.octets
    if span.first.version != 4:
        return None
    box: list[frozenset[int]] = []
    for shift in (24, 16, 8, 0):
        low, high = int(span.first) >> shift, int(span.last) >> shift
        box.append(_ANY_OCTET if high - low >= 255 else frozenset(n & 255 for n in range(low, high + 1)))
    return tuple(box)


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
    """Reduce a URL / host:port / host / IP to a bare lowercase host or IP."""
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
        elif "@" not in t and t.count(":") == 1 and _as_ip(t) is None:  # host:port, not bare IPv6
            t = t.split(":", 1)[0]
    return t.lower().rstrip(".")


_URL_HOST_RE = re.compile(r"https?://(?!\[)([^/\s:\"'`)]+(?::\d+)?)", re.I)
_BARE_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6_RE = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])")
_HOSTNAME_RE = re.compile(
    r"(?<![\w@./-])(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+([a-zA-Z]{2,24})\b")

_FILE_EXT = frozenset(
    "py js ts tsx jsx mjs cjs json txt md markdown sh bash zsh fish yml yaml toml cfg ini conf log "
    "png jpg jpeg gif webp ico bmp svg css scss sass less html htm xml csv tsv pdf doc docx xls xlsx "
    "zip tar gz tgz bz2 xz 7z rar lock env sample sql db sqlite so dll dylib exe out bin dat bak tmp "
    "swp key pem crt cert pfx pub asc gpg sig c cc cpp cxx h hpp hh go rs rb php java kt kts scala "
    "swift lua pl pm r m mm ttf otf woff woff2 eot map o a class jar war ear apk ipa aab dex smali "
    "gradle properties lock mod sum dockerfile gitignore npmrc".split())

_NOT_TLDS = frozenset(
    "evaluate load path connect close open read write send recv listen accept bind "
    "decode encode parse format split join strip replace find search match compile "
    "execute call apply invoke create update remove append insert push pop init setup "
    "start stop reset flush sync validate verify check print log debug warn error sleep "
    "lock unlock wait release keys values items entries length text content headers body "
    "method status result response request session config settings environ getenv dumps "
    "loads urlopen makefile popen communicate readline readlines writelines "
    "row rows rowcount cursor fetchone fetchall fetchmany commit rollback executemany "
    "lastrowid description".split())


_CIDR_RE = re.compile(r"(?<![\w./])(?:\d{1,3}\.){3}\d{1,3}/\d{1,3}(?![\w./])")
_PREFIX_RE = re.compile(r"/\d{1,3}(?![\w./])")
_IP_PAIR_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}-(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_OCTET_TOKEN_RE = re.compile(rf"(?<![\w.,*-])(?:{_OCTET}\.){{3}}{_OCTET}(?![\w.*-])")
_HEX_DOTTED_RE = re.compile(r"(?<![\w.])(?:(?:0[xX][0-9a-fA-F]+|\d+)\.){1,3}(?:0[xX][0-9a-fA-F]+|\d+)(?![\w.])")
_INT_HOST_RE = re.compile(r"(?<![\w.:/=+(\[{-])(0[xX][0-9a-fA-F]{7,8}|\d{8,11})(?![\w.])")
_SMALLEST_INT_HOST = 1 << 24
_COMMAND_BREAK_RE = re.compile(r"[|;&\n(`]")
_LOCAL_TOOLS = frozenset(
    "echo printf head tail dd truncate sleep split fallocate seq kill date touch grep egrep fgrep rg sed awk "
    "cut wc test expr bc sort uniq tr".split())
_SKIPPED_WORDS = frozenset({"sudo", "doas", "nohup", "command", "builtin", "exec", "env", "stdbuf", "nice",
                            "ionice", "setsid", "proxychains", "proxychains4", "torsocks", "unbuffer", "time",
                            "timeout"})
_WRAPPER_ARG_RE = re.compile(r"-\S*|\d+(?:\.\d+)?[smhd]?")
_NUMBER_OPTION_WORDS = frozenset(
    "size filesize rate time timeout retry retries delay count bytes lines limit max min port ports seed wait "
    "depth length threads pid offset skip interval ttl mtu".split())


def _follows_number_option(command: str, position: int) -> bool:
    words = command[:position].split()
    if not words or not words[-1].startswith("--"):
        return False
    parts = words[-1].lstrip("-").lower().split("-")
    return parts[0] not in ("no", "ignore") and parts[-1] in _NUMBER_OPTION_WORDS


def _runs_local_tool(command: str, position: int) -> bool:
    start = 0
    for brk in _COMMAND_BREAK_RE.finditer(command, 0, position):
        start = brk.end()
    for word in command[start:position].split():
        if word in _SKIPPED_WORDS or "=" in word or _WRAPPER_ARG_RE.fullmatch(word):
            continue
        return word.rsplit("/", 1)[-1] in _LOCAL_TOOLS
    return False


def _ranges_in_command(cmd: str) -> list[str]:
    found = [m.group(0) for m in _CIDR_RE.finditer(cmd)]
    for m in _IPV6_RE.finditer(cmd):
        prefix = _PREFIX_RE.match(cmd, m.end())
        if prefix and _looks_ipv6(m.group(0)):
            found.append(m.group(0) + prefix.group(0))
    found += [m.group(0) for m in _IP_PAIR_RE.finditer(cmd)]
    found += [m.group(0) for m in _OCTET_TOKEN_RE.finditer(cmd) if any(c in m.group(0) for c in "-,*")]
    found += [m.group(0).lower() for m in _HEX_DOTTED_RE.finditer(cmd) if "x" in m.group(0).lower()]
    return found


def _integer_hosts_in_command(cmd: str) -> list[str]:
    found: list[str] = []
    for m in _INT_HOST_RE.finditer(cmd):
        ip = _as_ip(m.group(1))
        if ip is None or int(ip) < _SMALLEST_INT_HOST:
            continue
        if cmd[:m.start()].rstrip().endswith(("(", "[", "{")):
            continue
        if _runs_local_tool(cmd, m.start()) or _follows_number_option(cmd, m.start()):
            continue
        found.append(str(ip))
    return found


def _looks_ipv6(tok: str) -> bool:
    return "::" in tok or any(c in "abcdefABCDEF" for c in tok)


def hosts_in_command(command: str) -> list[str]:
    """Best-effort extraction of target hosts from a shell command: hostnames from
    http(s) URLs (including integer-encoded IPv4 like http://2130706433/), bare
    IPv4 and IPv6 addresses, and bare FQDNs (excluding tokens whose last label is a
    common file extension). Address ranges (10.0.0.0/8, 10.0.0.1-50) are returned
    whole so in_scope can check both ends, and an address written as one integer
    (3405803797, 0xcb007115) is returned in dotted form. Encoded-IP forms are
    canonicalised in in_scope. Used to scope-gate free-form commands without
    false-positiving on flags/paths/filenames."""
    cmd = command or ""
    raw: list[str] = list(_URL_HOST_RE.findall(cmd)) + list(_BARE_IP_RE.findall(cmd))
    raw += [m for m in _IPV6_RE.findall(cmd) if _looks_ipv6(m)]
    for m in _HOSTNAME_RE.finditer(cmd):
        tld = m.group(1).lower()
        if tld in _FILE_EXT or tld in _NOT_TLDS:
            continue
        if m.end() < len(cmd) and cmd[m.end()] == "(":
            continue
        raw.append(m.group(0))
    seen: set[str] = set()
    out: list[str] = []
    for h in raw:
        host = target_host(h.split("@")[-1].strip("[]")).strip("[]")
        if host and "[" not in host and host not in seen:
            seen.add(host)
            out.append(host)
    for whole in _ranges_in_command(cmd) + _integer_hosts_in_command(cmd):
        if whole not in seen:
            seen.add(whole)
            out.append(whole)
    return out


_MAPPED_FIRST = ipaddress.IPv6Address("::ffff:0.0.0.0")
_MAPPED_LAST = ipaddress.IPv6Address("::ffff:255.255.255.255")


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
        numbers = [int(p, 16 if p[:2].lower() == "0x" else 8 if len(p) > 1 and p[0] == "0" else 10) for p in parts]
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


def _range_within(span: _Range, entry: str) -> bool:
    allowed = _entry_range(entry)
    if allowed is None:
        return span.first == span.last and span.first == _as_ip(target_host(entry))
    if allowed.octets is not None:
        box = _octet_box(span)
        return box is not None and all(got <= ok for got, ok in zip(box, allowed.octets, strict=True))
    return span.first.version == allowed.first.version and allowed.first <= span.first and span.last <= allowed.last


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


_LOCAL_READERS = frozenset(
    "cat head tail ls stat file wc grep egrep fgrep zgrep zcat cut diff cmp strings od hexdump "
    "md5sum sha1sum sha256sum test [ cd pwd mkdir rmdir rm touch chmod true false".split())
_DEV_SOCKET_HOST_RE = re.compile(r"/dev/(?:tcp|udp)/([^/\s\"'`]+)", re.I)


def _only_reads_local_files(command: str) -> bool:
    try:
        cmds, subs = shell_commands(command or "")
    except ValueError:
        return False
    if subs or not cmds:
        return False
    for words, redirs, _lead in cmds:
        if any(target != "/dev/null" and not (op.endswith(">&") and target in _STD_FDS) for op, target in redirs):
            return False
        if not words or words[0] not in _LOCAL_READERS:
            return False
    return True


def _command_token_candidates(command: str) -> list[str]:
    try:
        tokens = shlex.split(command or "", posix=True)
    except ValueError:
        tokens = (command or "").split()
    out: list[str] = _DEV_SOCKET_HOST_RE.findall(command or "")
    for tok in tokens:
        pieces = tok.split() if any(c.isspace() for c in tok) else [tok]
        for raw in pieces:
            for seg in re.split(r"[;|&()]+|,(?=[A-Za-z][A-Za-z0-9+.-]*://)", raw):
                cand = seg.strip(" \"'`<>{}")
                if not cand:
                    continue
                eq = cand.find("=")
                scheme = cand.find("://")
                if eq != -1 and (scheme == -1 or eq < scheme):
                    cand = cand[eq + 1:].strip(" \"'`<>{}")
                if cand.startswith(("//", "\\\\")):
                    cand = re.split(r"[/\\]", cand.lstrip("/\\"), maxsplit=1)[0]
                elif re.match(r"-[A-Za-z][^-]", cand):
                    cand = cand[2:]
                if not cand or cand.startswith(("-", "/", "./", "../", "~/")):
                    continue
                cand = cand.rstrip(",;").rstrip("\"'`")
                if cand.endswith(":") and cand.count(":") == 1:
                    cand = cand[:-1]
                if not cand:
                    continue
                out.append(cand)
                if "://" not in cand:
                    if "@" in cand:
                        after_at = cand.rsplit("@", 1)[1]
                        if after_at:
                            out.append(after_at)
                    elif "," in cand and _entry_range(cand) is None:
                        for item in cand.split(","):
                            item = item.strip(" \"'`")
                            if item:
                                out.append(item)
                    elif cand.count(":") >= 2 and _as_ip(cand) is None and not cand.startswith("["):
                        out.extend(piece for piece in cand.split(":") if piece)
    return out


def excluded_in_command(command: str, exclusions: list[str] | None) -> list[str]:
    """Excluded hosts or ranges referenced anywhere in a shell command, including bare
    single-label hostnames and archive-like TLDs that hosts_in_command filters out. A line that
    only reads local files names no host to contact, so it is left alone."""
    entries = [s.strip() for s in (exclusions or []) if s and s.strip()]
    if not entries or _only_reads_local_files(command):
        return []
    seen: set[str] = set()
    found: list[str] = []
    for host in hosts_in_command(command):
        if is_excluded(host, entries) and host not in seen:
            seen.add(host)
            found.append(host)
    for cand in _command_token_candidates(command):
        if not is_excluded(cand, entries):
            continue
        label = cand if _entry_range(cand) is not None else (target_host(cand) or cand)
        if label not in seen:
            seen.add(label)
            found.append(label)
    return found


def is_excluded(target: str, exclusions: list[str] | None) -> bool:
    """True if target matches any exclusion entry by host, wildcard or overlapping address range."""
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


_EXCLUDABLE_RE = re.compile(r"(?:\*\.)?[a-z0-9_-]+(?:\.[a-z0-9_-]+)*")


def can_exclude(entry: str) -> bool:
    """True when an exclusion entry names a host, wildcard, address or range that is_excluded can match."""
    try:
        if _address_range(entry) is not None:
            return True
    except ValueError:
        return False
    host = target_host(entry)
    return _as_ip(host) is not None or _EXCLUDABLE_RE.fullmatch(host) is not None


def in_scope(target: str, scope: list[str] | None, exclusions: list[str] | None = None) -> bool:
    """True if target falls within scope and is not excluded. An empty scope is unrestricted by
    design (the UI documents this); exclusions are always enforced when present."""
    if is_excluded(target, exclusions):
        return False
    entries = [s.strip() for s in (scope or []) if s and s.strip()]
    if not entries:
        return True
    try:
        span = _address_range(target)
    except ValueError:
        return False
    if span is not None:
        return any(_range_within(span, entry) for entry in entries)
    host = target_host(target)
    if not host:
        return False
    ip = _as_ip(host)
    for entry in entries:
        if _entry_range(entry) is not None:
            if ip is not None and _range_within(_Range(ip, ip), entry):
                return True
            continue
        eh = target_host(entry)
        if not eh:
            continue
        if ip is not None and ip == _as_ip(eh):
            return True
        if eh.startswith("*."):
            base = eh[2:]
            if host == base or host.endswith("." + base):
                return True
        elif host == eh or host.endswith("." + eh):
            return True
    return False


_DESTRUCTIVE = [
    re.compile(r"\bmkfs(\.\w+)?\b", re.I),
    re.compile(r"\bdd\b[^\n]*\bof=/dev/(sd|nvme|vd|hd)", re.I),
    re.compile(r">\s*/dev/(sd|nvme|vd|hd)\w+", re.I),
    re.compile(r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", re.I),
    re.compile(r"\b(shutdown|reboot|halt|poweroff|init\s+0|init\s+6)\b", re.I),
    re.compile(r"\bchmod\s+-R\s+0?00\s+/(?:\s|$)", re.I),
    re.compile(r"\b(wipefs|shred)\b[^\n]*\b/dev/", re.I),
]

_RM = re.compile(r"\brm\b((?:\s+-\S+)+)\s+(\S.*)?", re.I)
_WIPE_TARGETS = {"/", "/*", "~", "$HOME", "/etc", "/var", "/usr", "/bin", "/sbin",
                 "/boot", "/lib", "/lib64", "/root", "/home", "/opt", "/sys", "/proc",
                 "/dev", "/srv"}


def _dangerous_rm(command: str) -> bool:
    for m in _RM.finditer(command):
        flags = m.group(1).lower()
        if "r" not in flags or "f" not in flags:
            continue
        for tok in (m.group(2) or "").split():
            norm = tok.rstrip("/") or "/"
            if tok in _WIPE_TARGETS or norm in _WIPE_TARGETS:
                return True
    return False


_HEREDOC_RE = re.compile(r"<<-?\s*[\"']?(\w+)[\"']?")
_FILE_WRITE_RE = re.compile(r">>?|(?<![\w-])tee\b")


def _strip_written_heredoc_bodies(command: str) -> str:
    """Drop the body of any heredoc that is written to a file (cat > f <<EOF, tee f <<EOF).
    That body is file content, not shell commands, so destructive-looking words in it
    (an exploit that mentions reboot, halt, rm) must not trip the denylist. A heredoc fed
    to an interpreter (bash <<EOF) has no file redirection and is left intact, so commands
    piped to a shell are still scanned."""
    lines = (command or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        m = _HEREDOC_RE.search(line)
        if m and _FILE_WRITE_RE.search(line):
            delim = m.group(1)
            i += 1
            while i < len(lines) and lines[i].strip() != delim:
                i += 1
            if i < len(lines):
                i += 1
            continue
        i += 1
    return "\n".join(out)


def is_destructive(command: str) -> bool:
    c = _strip_written_heredoc_bodies(command or "")
    return _dangerous_rm(c) or any(p.search(c) for p in _DESTRUCTIVE)


_ENGAGEMENT_RESTRICTED = ("read_only", "no_exploit")

_EXEC_EXT = (r"(?:php\d?|phtml|phar|pht|jsp|jspx|asp|aspx|ashx|asmx|cer|war|ear|sh|bash|py|pl|rb|cgi|exe|elf|"
             r"bin|so|dll|ps1|bat|cmd|vbs|hta)")

_SH_OPS = ("&&", "||", ";;", "|&", ";", "|", "&", "(", ")")
_SH_REDIRS = ("&>>", "&>", ">>", ">&", ">|", "<<<", "<<", "<>", "<&", ">", "<")
_SH_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time", "done", "fi",
                          "esac"})
_SH_WRAPPERS = frozenset({"sudo", "doas", "nohup", "command", "builtin", "exec", "env", "stdbuf", "nice", "ionice",
                          "setsid", "proxychains", "proxychains4", "torsocks", "unbuffer"})
_SH_WRAPPER_ARG_OPTS = frozenset({"-u", "-g", "-n", "-c", "-C", "-o", "-e", "-p", "-U", "-D"})
_SH_ASSIGN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "mksh", "ash", "rbash", "tcsh", "csh", "fish", "busybox"})


def _tick_end(s: str, i: int) -> int:
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == "`":
            return i
        i += 1
    raise ValueError("unterminated backtick")


def _subst_end(s: str, i: int) -> int:
    depth = 1
    quote = ""
    while i < len(s):
        c = s[i]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            i += 1
        elif s.startswith("$(", i):
            i = _subst_end(s, i + 2)
        elif c == "`":
            i = _tick_end(s, i + 1)
        elif c == '"':
            quote = "" if quote else '"'
        elif quote:
            pass
        elif c == "'":
            quote = "'"
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unterminated command substitution")


def _dquote(s: str, i: int, buf: list[str], subs: list[str]) -> int:
    while i < len(s):
        c = s[i]
        if c == '"':
            return i + 1
        if c == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt in '$`"\\':
                buf.append(nxt)
            elif nxt != "\n":
                buf.append(c + nxt)
            i += 2
            continue
        if s.startswith("$(", i):
            j = _subst_end(s, i + 2)
            subs.append(s[i + 2:j])
            buf.append(s[i:j + 1])
            i = j + 1
            continue
        if c == "`":
            j = _tick_end(s, i + 1)
            subs.append(s[i + 1:j])
            buf.append(s[i:j + 1])
            i = j + 1
            continue
        buf.append(c)
        i += 1
    raise ValueError("unterminated double quote")


def shell_tokens(line: str, subs: list[str]) -> list[tuple[str, str]]:
    """Split a shell line into words ("w"), operators ("op") and redirections ("r"); ValueError on bad quoting."""
    toks: list[tuple[str, str]] = []
    buf: list[str] = []
    started = quoted = False

    def end_word() -> None:
        nonlocal buf, started, quoted
        if started:
            toks.append(("w", "".join(buf)))
        buf, started, quoted = [], False, False

    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c in " \t\r":
            end_word()
            i += 1
        elif c == "\n":
            end_word()
            toks.append(("op", ";"))
            i += 1
        elif c == "\\":
            if i + 1 < n and line[i + 1] != "\n":
                buf.append(line[i + 1])
                started = quoted = True
            i += 2
        elif c == "'":
            j = line.find("'", i + 1)
            if j < 0:
                raise ValueError("unterminated single quote")
            buf.append(line[i + 1:j])
            started = quoted = True
            i = j + 1
        elif c == '"':
            i = _dquote(line, i + 1, buf, subs)
            started = quoted = True
        elif line.startswith("$(", i):
            j = _subst_end(line, i + 2)
            subs.append(line[i + 2:j])
            buf.append(line[i:j + 1])
            started = True
            i = j + 1
        elif c == "`":
            j = _tick_end(line, i + 1)
            subs.append(line[i + 1:j])
            buf.append(line[i:j + 1])
            started = True
            i = j + 1
        elif line.startswith("${", i):
            j = line.find("}", i)
            if j < 0:
                raise ValueError("unterminated parameter expansion")
            buf.append(line[i:j + 1])
            started = True
            i = j + 1
        elif c == "#" and not started:
            j = line.find("\n", i)
            i = n if j < 0 else j
        elif line.startswith(("<(", ">("), i):
            end_word()
            toks.append(("op", "("))
            i += 2
        else:
            red = next((r for r in _SH_REDIRS if line.startswith(r, i)), None)
            op = None if red else next((o for o in _SH_OPS if line.startswith(o, i)), None)
            if red:
                fd = ""
                if started and not quoted and "".join(buf).isdigit():
                    fd = "".join(buf)
                    buf, started = [], False
                else:
                    end_word()
                toks.append(("r", fd + red))
                i += len(red)
            elif op:
                end_word()
                toks.append(("op", op))
                i += len(op)
            else:
                buf.append(c)
                started = True
                i += 1
    end_word()
    return toks


ShellCommand = tuple[list[str], list[tuple[str, str]], str]


def shell_commands(line: str) -> tuple[list[ShellCommand], list[str]]:
    """Simple commands (words, redirections, preceding operator) and command substitution bodies of a shell line."""
    subs: list[str] = []
    toks = shell_tokens(line, subs)
    cmds: list[ShellCommand] = []
    words: list[str] = []
    redirs: list[tuple[str, str]] = []
    lead = ";"
    k = 0
    while k < len(toks):
        kind, val = toks[k]
        if kind == "r":
            if k + 1 < len(toks) and toks[k + 1][0] == "w":
                redirs.append((val, toks[k + 1][1]))
                k += 2
            else:
                redirs.append((val, ""))
                k += 1
        elif kind == "op":
            if words or redirs:
                cmds.append((words, redirs, lead))
            words, redirs, lead = [], [], val
            k += 1
        else:
            words.append(val)
            k += 1
    if words or redirs:
        cmds.append((words, redirs, lead))
    return cmds, subs


def command_start(words: list[str]) -> int:
    """Index of the word that names the program, past assignments, keywords and wrappers such as sudo or timeout."""
    i = 0
    while i < len(words):
        w = words[i]
        base = w.rsplit("/", 1)[-1]
        if _SH_ASSIGN_RE.match(w) or w in _SH_KEYWORDS:
            i += 1
        elif base in _SH_WRAPPERS:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in _SH_WRAPPER_ARG_OPTS else 1
        elif base == "timeout":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-s", "-k", "--signal", "--kill-after") else 1
            i += 1
        else:
            return i
    return i


def shell_c_script(args: list[str]) -> str | None:
    """The script a shell runs with -c, or None when it reads a file or its input instead."""
    for j, a in enumerate(args):
        if a.startswith("-") and not a.startswith("--") and "c" in a[1:]:
            return args[j + 1] if j + 1 < len(args) else ""
        if not a.startswith(("-", "+")):
            return None
    return None


_DEV_SOCKET_RE = re.compile(r"/dev/(?:tcp|udp)/", re.I)
_SHELL_META_RE = re.compile(r"[\s;&|<>`$()]")
_INTERPRETER_RE = re.compile(r"(?:python[\d.]*|perl[\d.]*|ruby[\d.]*|php[\d.]*|node(?:js)?|lua[\d.]*|[gmn]?awk|"
                             r"tclsh[\d.]*|expect|pwsh|powershell)", re.I)
_CODE_RUNNERS = frozenset({"eval", "source", ".", "xargs", "parallel", "script"})
_SOCKET_SAFE = frozenset({"cat", "head", "tail", "echo", "printf", "read", "dd", "xxd", "od", "hexdump", "strings",
                          "grep", "egrep", "fgrep", "true", ":", "sleep", "base64", "tr", "cut", "wc"})
_STD_FDS = frozenset({"0", "1", "2", "-"})


def _wired_to_socket(redirs: list[tuple[str, str]]) -> bool:
    return any(_DEV_SOCKET_RE.search(target) or (op.endswith("&") and target not in _STD_FDS)
               for op, target in redirs)


def _dev_socket_shell(text: str, depth: int = 0) -> bool:
    if depth > 4:
        return True
    try:
        cmds, subs = shell_commands(text)
    except ValueError:
        return True
    nested = list(subs)
    for words, redirs, _lead in cmds:
        start = command_start(words)
        wired = _wired_to_socket(redirs)
        nested.extend(w for w in words if _DEV_SOCKET_RE.search(w) and _SHELL_META_RE.search(w))
        if start >= len(words):
            if wired and "exec" not in (w.rsplit("/", 1)[-1] for w in words):
                return True
            continue
        name = words[start].rsplit("/", 1)[-1]
        if words[start].startswith(("$", "`")) or name in _CODE_RUNNERS or _INTERPRETER_RE.fullmatch(name):
            return True
        if name in SHELLS:
            script = shell_c_script(words[start + 1:])
            if script is None or wired:
                return True
            nested.append(script)
            continue
        if wired and name not in _SOCKET_SAFE:
            return True
    return any(_dev_socket_shell(t, depth + 1) for t in nested)


_NO_EXPLOIT_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:nc|ncat|netcat|nc\.traditional|nc\.openbsd)\b[^\n|;&]*\s(?:-[a-z]*[ec]\b|--(?:sh-)?exec\b)",
                re.I), "netcat with -e or -c (a reverse or bind shell)"),
    (re.compile(r"\bmkfifo\b[^\n]*\b(?:nc|ncat|netcat|telnet|openssl)\b", re.I), "a named-pipe reverse shell"),
    (re.compile(r"\bsocat\b[^\n]*\b(?:exec|system):", re.I), "socat exec (a shell)"),
    (re.compile(r"\bsocket\b.*\bconnect\b.*\b(?:subprocess|pty\.spawn|dup2|/bin/(?:ba)?sh|exec)\b", re.I | re.S),
     "a scripted reverse shell"),
    (re.compile(r"\bfsockopen\s*\(", re.I), "a scripted reverse shell (fsockopen)"),
    (re.compile(r"\b(?:TCPSocket|TCPClient|Net\.Sockets)\b"), "a scripted reverse shell (TCP client)"),
    (re.compile(r"\b(?:nc|ncat|netcat|nc\.traditional|nc\.openbsd)\b[^\n|;&]*\s(?:-[a-z]*l[a-z]*\b|--listen\b)",
                re.I), "a netcat listener"),
    (re.compile(r"\bsocat\b[^\n]*\btcp[46]?-listen", re.I), "a socat listener"),
    (re.compile(r"\bpwncat(?:-cs)?\b", re.I), "a shell handler (pwncat)"),
    (re.compile(r"\bmulti/handler\b", re.I), "a Metasploit shell handler"),
    (re.compile(r"\bmsfvenom\b", re.I), "payload generation (msfvenom)"),
    (re.compile(r"\b(?:use|run)\s+(?:exploit|post|payload)/", re.I), "a Metasploit exploit or post module"),
    (re.compile(r"\bmsfconsole\b[^\n]*\b(?:exploit|post)/", re.I), "a Metasploit exploit or post module"),
    (re.compile(r"\b(?:python[23]?|ruby|perl|php|bash|sh|node)\s+\S*exploit\S*\.(?:py|rb|pl|php|sh|js)\b", re.I),
     "running an exploit script"),
    (re.compile(r"\bsqlmap\b[^\n]*\s--(?:os-shell|os-cmd|os-pwn|os-smbrelay|os-bof|priv-esc|file-write|file-dest|"
                r"file-read|sql-shell|sql-query|sql-file|reg-add|reg-del|reg-read|udf-inject|shared-lib|dump|dump-all|"
                r"passwords)\b", re.I), "sqlmap beyond detection (OS access, file access, SQL shell or a data dump)"),
    (re.compile(r"\bsqlmap\b[^\n]*\s(?:-a|--all)(?=\s|$)", re.I), "sqlmap beyond detection (retrieve everything)"),
    (re.compile(r"\binto\s+(?:out|dump)file\b", re.I), "a file write through SQL (INTO OUTFILE)"),
    (re.compile(r"\bxp_cmdshell\b", re.I), "OS commands through SQL (xp_cmdshell)"),
    (re.compile(r"(?:system|exec|passthru|shell_exec|popen|proc_open|eval|assert)\s*\(\s*\$_(?:GET|POST|REQUEST|COOKIE|"
                r"SERVER)", re.I), "web shell content"),
    (re.compile(r"Runtime\s*\.\s*getRuntime\s*\(\s*\)\s*\.\s*exec", re.I), "web shell content (JSP exec)"),
    (re.compile(r"WScript\.Shell", re.I), "web shell content (WScript.Shell)"),
    (re.compile(r"(?:^|[;&|(]\s*|\bsudo\s+)john(?:\s|$)", re.I | re.M), "password hash cracking (john)"),
    (re.compile(r"\bhashcat\b", re.I), "password hash cracking (hashcat)"),
    (re.compile(r"\bunshadow\b", re.I), "password hash cracking (unshadow)"),
    (re.compile(r"\bsshpass\b", re.I), "logging in with recovered credentials (sshpass)"),
    (re.compile(r"(?:>>?|\btee\b(?:\s+-a)?)\s*\S*authorized_keys\b", re.I), "persistence (authorized_keys write)"),
    (re.compile(r"\bcrontab\s+(?!-l\b)\S|\|\s*crontab\b", re.I), "persistence (crontab)"),
    (re.compile(r">>?\s*/etc/(?:cron|sudoers|passwd|shadow|rc\.local|systemd)", re.I),
     "persistence (system file write)"),
    (re.compile(r"\b(?:useradd|adduser|usermod)\b|\bnet\s+user\s+\S+\s+\S+\s+/add\b", re.I), "persistence (new account)"),
    (re.compile(r"\bsystemctl\s+enable\b", re.I), "persistence (systemd service)"),
    (re.compile(r"\b(?:impacket-)?(?:psexec|wmiexec|smbexec|atexec|dcomexec|secretsdump)(?:\.py)?\b", re.I),
     "lateral movement or credential dumping (impacket)"),
    (re.compile(r"\bevil-winrm\b", re.I), "lateral movement (evil-winrm)"),
    (re.compile(r"\bmimikatz\b", re.I), "credential dumping (mimikatz)"),
    (re.compile(r"\b(?:netexec|nxc|crackmapexec|cme)\b[^\n]*\s(?:-x|-X|--exec-method|--sam|--lsa|--ntds|-M)\b"),
     "lateral movement or credential dumping (netexec)"),
    (re.compile(r"\b(?:chisel|ligolo(?:-ng)?|sshuttle)\b", re.I), "pivoting"),
    (re.compile(r"\bssh\b[^\n]*\s-[a-zA-Z]*[DRL]\s", re.S), "pivoting (SSH port forwarding)"),
]

_SQL_CLIENT_RE = re.compile(r"\bcurl\b|\bwget\b|https?://|\bsqlmap\b|\bmysql\b|\bmariadb\b|\bpsql\b|\bsqlcmd\b|"
                            r"\bmssqlclient\b|\bsqsh\b|\bredis-cli\b|\bmongo(?:sh)?\b", re.I)
_SQL_WRITE_RE = re.compile(r"\b(?:drop|truncate|alter)\s+(?:table|database|schema)\b|\bdelete\s+from\b|"
                           r"\binsert\s+into\b|\bupdate\s+[\w.`\"\[\]]+\s+set\b", re.I)

_CURL_EXEC_UPLOAD = [
    re.compile(r"(?:-F|--form)\s*['\"]?[^=\s'\"]+=@['\"]?[^\s'\";]*\." + _EXEC_EXT + r"\b", re.I),
    re.compile(r"(?:-T|--upload-file)\s+['\"]?[^\s'\"]*\." + _EXEC_EXT + r"\b", re.I),
    re.compile(r"--data-binary\s+['\"]?@[^\s'\"]*\." + _EXEC_EXT + r"\b", re.I),
]

_READ_ONLY_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:hydra|medusa|patator|ncrack|crowbar)\b", re.I), "brute forcing logins"),
    (re.compile(r"\bkerbrute\s+(?:bruteuser|bruteforce|passwordspray)\b", re.I), "brute forcing logins (kerbrute)"),
    (re.compile(r"\b(?:netexec|nxc|crackmapexec|cme)\b[^\n]*\s-p\s+\S+\.(?:txt|lst|list)\b", re.I),
     "password spraying (netexec)"),
    (re.compile(r"\bwpscan\b[^\n]*\s(?:--passwords|-P)\s", re.I), "brute forcing logins (wpscan)"),
    (re.compile(r"\bsqlmap\b[^\n]*\s--risk[= ]?3\b", re.I), "sqlmap at risk 3 (payloads that can change data)"),
    (re.compile(r"\bsmbclient\b[^\n]*\b(?:put|mput|mkdir|rmdir|rm|del|rename)\b", re.I), "a write to an SMB share"),
]

_CURL_WRITES = [
    re.compile(r"(?:-F|--form)\s*['\"]?[^=\s'\"]+=@", re.I),
    re.compile(r"(?:-T|--upload-file)\s+\S", re.I),
    re.compile(r"(?:-X|--request)\s*['\"]?(?:PUT|DELETE|PATCH)\b", re.I),
]
_WGET_WRITE_RE = re.compile(r"\bwget\b[^\n]*--method[= ]['\"]?(?:PUT|DELETE|PATCH)\b", re.I)

_SQL_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)


def _decoded(command: str) -> str:
    text = unquote(unquote(command)).replace("+", " ")
    return _SQL_COMMENT_RE.sub(" ", text)


def engagement_block(command: str, mode: str) -> str | None:
    """Why a command is outside the engagement mode (read_only or no_exploit), or None when it is allowed."""
    if mode not in _ENGAGEMENT_RESTRICTED:
        return None
    raw = command or ""
    texts = (raw, _decoded(raw))
    for text in texts:
        if _DEV_SOCKET_RE.search(text) and _dev_socket_shell(text):
            return "a reverse shell one-liner (/dev/tcp redirect)"
        for pattern, reason in _NO_EXPLOIT_RULES:
            if pattern.search(text):
                return reason
    if _SQL_CLIENT_RE.search(raw) and any(_SQL_WRITE_RE.search(t) for t in texts):
        return "a data change through SQL (INSERT, UPDATE, DELETE, DROP)"
    is_curl = re.search(r"\bcurl\b", raw, re.I) is not None
    if is_curl and any(p.search(raw) for p in _CURL_EXEC_UPLOAD):
        return "uploading executable content"
    if mode != "read_only":
        return None
    for pattern, reason in _READ_ONLY_RULES:
        if pattern.search(raw):
            return reason
    if is_curl and any(p.search(raw) for p in _CURL_WRITES):
        return "a request that writes to the target (upload, PUT, PATCH or DELETE)"
    if _WGET_WRITE_RE.search(raw):
        return "a request that writes to the target (PUT, PATCH or DELETE)"
    return None


_MSF_RESTRICTED_PREFIXES = ("exploit/", "post/", "payload/", "payloads/", "auxiliary/admin/")


def engagement_block_msf(module: str, mode: str) -> str | None:
    """Why a Metasploit module is outside the engagement mode, or None when it is allowed."""
    if mode not in _ENGAGEMENT_RESTRICTED:
        return None
    m = (module or "").strip().lower().lstrip("/")
    if m.startswith(_MSF_RESTRICTED_PREFIXES):
        return "a Metasploit exploit, post or admin module"
    if mode == "read_only" and ("_login" in m or "brute" in m):
        return "a Metasploit login brute force module"
    return None
