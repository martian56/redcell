"""In-scope validation and a destructive-command denylist, enforced in code at the
tool boundary so a hallucinated or injected target can't be scanned/exploited and
an obviously destructive command can't run. Pure and unit-testable."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse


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


def _as_network(value: str):
    if "/" not in value:
        return None
    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError:
        return None


def target_host(target: str) -> str:
    """Reduce a URL / host:port / host / IP to a bare lowercase host or IP."""
    t = (target or "").strip()
    if not t:
        return ""
    if "://" in t:
        t = urlparse(t).hostname or ""
    else:
        t = t.split("/", 1)[0]
        if t.count(":") == 1 and _as_ip(t) is None:  # host:port, not bare IPv6
            t = t.split(":", 1)[0]
    return t.lower().rstrip(".")


def _scope_host(entry: str) -> str:
    e = (entry or "").strip().lower()
    if "://" in e:
        e = urlparse(e).hostname or ""
    return e.split("/", 1)[0].rstrip(".")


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


def _looks_ipv6(tok: str) -> bool:
    return "::" in tok or any(c in "abcdefABCDEF" for c in tok)


def hosts_in_command(command: str) -> list[str]:
    """Best-effort extraction of target hosts from a shell command: hostnames from
    http(s) URLs (including integer-encoded IPv4 like http://2130706433/), bare
    IPv4 and IPv6 addresses, and bare FQDNs (excluding tokens whose last label is a
    common file extension). Encoded-IP forms are canonicalised in in_scope. Used to
    scope-gate free-form commands without false-positiving on flags/paths/filenames."""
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
        host = target_host(h.split("@")[-1]).strip("[]")
        if host and "[" not in host and host not in seen:
            seen.add(host)
            out.append(host)
    return out


def in_scope(target: str, scope: list[str] | None) -> bool:
    """True if target falls within scope. An empty scope is unrestricted by design
    (the UI documents this); a non-empty scope is enforced."""
    entries = [s.strip() for s in (scope or []) if s and s.strip()]
    if not entries:
        return True
    host = target_host(target)
    if not host:
        return False
    ip = _as_ip(host)
    for entry in entries:
        net = _as_network(entry)
        if net is not None:
            if ip is not None and ip in net:
                return True
            continue
        eh = _scope_host(entry)
        if not eh:
            continue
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
