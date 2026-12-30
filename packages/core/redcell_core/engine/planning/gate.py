"""The planning gate: the only tools a planning chat may run, and the light footprinting they allow.

Planning happens before the operator has started the run, so nothing here may touch a host the
operator did not name, and nothing may go beyond looking: no sweeps, fuzzing, brute force,
exploitation, logins or writes. Every check lives here, not in the prompt."""

from __future__ import annotations

import ipaddress
import json
import re
import shlex
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .. import scope as scope_mod
from .heuristics import CIDR_RE, URL_RE, domains_in

COMMON_WEB_PORTS = (80, 443, 8000, 8080, 8443, 8888)
PROBE_PATHS = ("", "/", "/robots.txt", "/sitemap.xml", "/.well-known/security.txt", "/favicon.ico")
FOOTPRINT_TOOLS = frozenset({"dns_lookup", "whois_lookup", "ct_lookup", "http_probe", "port_check"})
PLANNING_TOOLS = FOOTPRINT_TOOLS | {"propose_settings", "request_start"}
DEFAULT_CALL_CAP = 20
DEFAULT_COST_CAP = 0.5
OUTPUT_CAP = 6000
TEXT_CAP = 200000

_HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_ARGS: dict[str, frozenset[str]] = {
    "dns_lookup": frozenset({"host"}),
    "whois_lookup": frozenset({"target"}),
    "ct_lookup": frozenset({"domain"}),
    "http_probe": frozenset({"url", "method"}),
    "port_check": frozenset({"host"}),
}
_UA = "Mozilla/5.0 (compatible; REDCELL planning)"
_DOMAIN_RE = re.compile(
    r"\b(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,126}[a-z]{2,63}\b", re.I)
_MAPPED_IPV4 = ipaddress.ip_network("::ffff:0:0/96")
_CONTROL_RE = re.compile(r"[\x00-\x02]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_CLAUSE_SPLIT = re.compile(r"(?:\s*[,;]\s*|\s+(but|except|excepting|excluding|however|whereas)\s+)", re.I)
_INSTRUCTION_BOUNDARY = re.compile(
    r"\s+(?:and|but|also|then)\s+(?=(?:please\s+)?"
    r"(?:do\s+not|don't|dont|never|must\s+not|should\s+not|shouldn't|may\s+not|can't|cannot|"
    r"skip|avoid|exclude|omit|leave|keep|stay|out[- ]of[- ]scope|off[- ]limits|not\s+in\s+scope|"
    r"test|scan|probe|attack|contact|target|include|footprint|check|look\s+at|visit|hit|touch|add|"
    r"focus|start|use)\b)", re.I)
_IPV6_RE = re.compile(
    r"(?<![0-9A-Za-z_:-])(?<!\d\.)"
    r"(?:\[[0-9A-Fa-f:.]+(?:%[0-9A-Za-z_.-]+)?\]|"
    r"[0-9A-Fa-f]*:[0-9A-Fa-f:.]*(?:%[0-9A-Za-z_.-]+)?)"
    r"(?:/\d{1,3})?"
    r"(?![0-9A-Za-z_:])")
_PLACEHOLDER_RE = re.compile(r"\x00(\d+)\x00")
_BARE_FILLER = re.compile(r"\b(?:and|or|also|then|plus|too|as\s+well|only|just)\b", re.I)
_HOST_NOUN = (r"(?:hosts?|hostnames?|servers?|machines?|box(?:es)?|vms?|nodes?|instances?|databases?|domains?|"
              r"sites?|systems?|targets?|ips?)")
_LABEL_WORDS = r"(?:\s(?:the|these|any|of|following|are|assets?|items?|list|" + _HOST_NOUN + r"))*"
_LABELLED_EXCLUSIONS = re.compile(
    r"\b(?:exclusions?|excluded|out[- ]of[- ]scope|not\s+in\s+scope|off[- ]limits|"
    r"(?:do\s+not|don't|dont|never|must\s+not|should\s+not)\s+"
    r"(?:test|scan|touch|probe|attack|contact|target|include)|skip|avoid|exclude|omit)" + _LABEL_WORDS +
    r"[*_]*\s*:[*_]*\s*", re.I)
_NEG_CUE = re.compile(
    r"\b(?:out[- ]of[- ]scope|off[- ]limits|not\s+in\s+scope|isn't\s+in\s+scope|aren't\s+in\s+scope|"
    r"forbidden|prohibited|exclusions?|excluded|excludes?|excluding|except(?:ing)?|skip|avoid|omit|"
    r"leave\s+(?:it\s+|them\s+)?out|leave\s+(?!(?:me|us)\s+alone\b)\S+\s+alone|left\s+out|keep\s+out|"
    r"keep\s+away|stay\s+away|stay\s+off|hands?\s+off|"
    r"never\s+(?:touch|test|scan|probe|attack|contact|target|include|hit|visit|footprint|check|look\s+at)|"
    r"(?:do\s+not|don't|dont|must\s+not|should\s+not|shouldn't|may\s+not|can't|cannot)\s+"
    r"(?:touch|test|scan|probe|attack|contact|target|include|hit|visit|footprint|check|look\s+at)|"
    r"not\s+(?:allowed|permitted|in\s+scope)|"
    r"no\s+(?:testing|scanning|probing|touching|access|attacks?)\s+(?:of|on|against)?|"
    r"not\s+a\s+target|not\s+to\s+be\s+(?:tested|touched|scanned|probed))\b", re.I)
_POS_CUE = re.compile(
    r"\b(?:test|scan|probe|attack|contact|target|include|footprint|check|look\s+at|visit|hit|touch|"
    r"add|focus|start|use|allowed|permitted|authorized|in\s+scope|okay|ok|fine|"
    r"you\s+(?:can|may|should)|please|go\s+ahead)\b", re.I)
_POS_INSTRUCTION = re.compile(
    r"^(?:(?:please|also|then|you\s(?:can|may|should)|go\sahead(?:\sand)?)\s)*"
    r"(?:test|scan|probe|attack|contact|target|include|footprint|check|look\s+at|visit|hit|touch|"
    r"add|focus|start|use)\b(?!-)|"
    r"\b(?:is|are|remains?|stays?)\s+(?:(?:still|also)\s+)?"
    r"(?:allowed|permitted|authorized|in\s+scope|okay|ok|fine)\b", re.I)
_LISTED_INSTRUCTION = re.compile(
    r"^(?:(?:please|also|then|you\s(?:can|may|should))\s)*"
    r"(?:test|scan|probe|attack|contact|target|include|footprint|check|look\s+at|visit|hit|touch|"
    r"add|focus\s+on|start\s+with|use)\s+(?:(?:only|just|the)\s+)?\x00", re.I)
_TRAILING_SEPARATOR = re.compile(r"(?:[,;&]|\b(?:and|or|nor))$", re.I)
_CONTRASTS = frozenset({"but", "except", "excepting", "excluding", "however", "whereas"})
_LIST_MARKER = re.compile(r"^\s*(?:[-*+\u2022]|\(?(?:\d+|[a-z])[.)])\s+", re.I)
_LABEL_LINE = re.compile(
    r"(?:the\s+following\s+(?:\w+\s+)?(?:is|are)\s+)?" + _NEG_CUE.pattern + _LABEL_WORDS, re.I)
_POSITIVE_LABEL = re.compile(
    r"^(?:(?:the|our|main|primary)\s)*(?:in[- ]scope|scope|targets?|included?|inclusions?|allowed|permitted|"
    r"authorized|test|scan|focus(?:\s+on)?)" + _LABEL_WORDS + r"[*_\s]*(?::|$)", re.I)
_SUBHEADING = re.compile(r"^" + _HOST_NOUN + r"[*_\s]*:$", re.I)
_DESCRIPTION = re.compile(r"^(?:test|scan|target)\s+(?:environments?|envs?|accounts?|" + _HOST_NOUN + r")\b", re.I)
_NARRATIVE = re.compile(
    r"^(?:we|i|you|let's|(?:the\s+)?(?:goal|objective|main|primary|focus|scope|target)\b.*\s(?:is|are))\b", re.I)
_URL_LIST_SPLIT = re.compile(r"[,;|]+")
_JOINED_URL = re.compile(r"[,;|]+(?=https?://)", re.I)
_FILE_NAME = (r"[a-z0-9_-]+\.(?:zip|gz|tar|tgz|bz2|7z|rar|bak|old|sql|db|log|txt|csv|json|xml|ya?ml|html?|php|aspx?|"
              r"jsp|js|css|png|jpe?g|gif|svg|ico|pdf|docx?|xlsx?|exe|dll|bin|conf|cfg|ini|env|pem|key)")
_JOINED_PATH_HOST = re.compile(
    r"[,;|]+(?!" + _FILE_NAME + r"(?:[:/,;|]|$))"
    r"(?=(?:(?:\*\.)?(?:[a-z0-9-]+\.)+[a-z]{2,63}|(?:\d{1,3}\.){3}\d{1,3})(?:[:/,;|]|$))", re.I)
_BARE_OPEN = re.compile(r"(?:\s*[:=]|\s+-+(?=\s))?[\s\"'`*(]*")
_BARE_LEAD = re.compile(
    r"(?:the|an?|any|all|our|my|your|their|this|that|these|those|called|named|on|to|at|with|from|of|against|"
    r"is|are|testing|scanning|probing|touching|attacking|contacting|hitting|visiting|"
    r"following|assets?|items?|list|" + _HOST_NOUN +
    r")(?![\w-]|\.\w)[\s:\"'`*(]*", re.I)
_BARE_TOKEN = re.compile(r"\x01+(?:/[^\s,;]*)?|[a-z0-9_](?:[a-z0-9_.-]*[a-z0-9_])?", re.I)
_BARE_TAIL = re.compile(r"(?::\d+)?[\"'`*)]*(?:\s+" + _HOST_NOUN + r"\b(?!-|\.\w))?", re.I)
_BARE_SEPARATOR = re.compile(r"[\s,;&/]*(?:(?:and|or|nor|plus|also|as\swell\sas)\b\s?)*", re.I)
_BARE_FOLLOW = re.compile(
    r"\s*(?:$|[,;:!?&/)\]]|\.(?!\w)|-+\s|\x02)|"
    r"\s+(?:and|or|nor|plus|also|but|except|excepting|excluding|however|whereas|then|on|in|at|for|from|with|"
    r"because|since|as|until|during|while|if|unless|when|it|they|that|which|is|are|please|now|today|too|"
    r"either|entirely|completely|" + _HOST_NOUN + r")\b", re.I)
_ASIDE = (r"(?:\s*\([^()\x02]*\)|"
          r"\s+(?:for\s+(?:now|today|the\s+moment)|at\s+the\s+moment|at\s+all|until\s+further\s+notice|"
          r"if\s+possible|right\s+now|today|now|too|please|entirely|completely)\b)")
_BARE_ASIDE = re.compile(_ASIDE, re.I)
_FILLER_WORD = re.compile(r"\s?(\x01|\w(?:[\w.'-]*\w)?|-+(?=\s))")
_TRAILING_ASIDE = re.compile(_ASIDE + r"\W*$", re.I)
_SUBJECT_TOKEN = re.compile(r"\x01+|[a-z0-9_](?:[a-z0-9_.'-]*[a-z0-9_])?|[^\s\"'`*]", re.I)
_SUBJECT_MODIFIER = re.compile(r"(?:the|these|those|our|my|your|both|all|following|" + _HOST_NOUN + r")", re.I)
_SUBJECT_ADVERBS = frozenset("also now still currently strictly completely all both".split())
_COPULAS = frozenset("is are remain remains stay stays".split())
_ITEM_SPLIT = re.compile(r"\s+(?:and|or|nor|plus)\s+|\s*[&/]\s*", re.I)
_NOT_HOSTS = frozenset(
    "it them they this that these those the a an any anything anyone all everything everyone nothing none "
    "something other others else rest same such each both either production prod scope limits port ports "
    "network networks subnet range ranges data users user customers downtime logins login credentials passwords "
    "exploitation exploits dos ddos i we you he she who what which there here now today yet too again ever "
    "entirely completely in on at for from to of with without by as if unless until when while during because "
    "since so is are was be not no only just moment notice possible testing scanning access load and or nor in-scope following "
    "asset assets item items list".split())

UNREAD_RULES = (f"The rules, the brief or an operator message is longer than {TEXT_CAP} characters, so what it rules "
                "out could not be read in full. No host is looked up while planning in this session. Tell the "
                "operator, and plan with what you have.")
NOT_PLANNING = ("{tool} is not available while planning. Before the operator starts the run you can only "
                "do light footprinting of hosts they named (dns_lookup, whois_lookup, ct_lookup, http_probe, "
                "port_check), propose_settings and request_start. Scanning, fuzzing, brute force, exploitation "
                "and logins wait until the run starts.")


def _ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(value.strip("[]"))
    except ValueError:
        return None


def _canonical_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    return scope_mod._as_ip((value or "").strip("[]"))


def _host_part(value: str) -> str:
    part = value.split("/", 1)[0]
    if part.startswith("["):
        inner, sep, rest = part[1:].partition("]")
        if not sep or (rest and not re.fullmatch(r":\d*", rest)):
            return ""
        try:
            return str(ipaddress.IPv6Address(inner))
        except ValueError:
            return ""
    if "@" not in part and part.count(":") == 1 and _ip(part) is None:
        return part.split(":", 1)[0]
    return part


def _contiguous_runs(values: frozenset[int]) -> list[tuple[int, int]]:
    ordered = sorted(values)
    runs: list[tuple[int, int]] = []
    start = prev = ordered[0]
    for item in ordered[1:]:
        if item == prev + 1:
            prev = item
        else:
            runs.append((start, prev))
            start = prev = item
    runs.append((start, prev))
    return runs


def _add_range_exclusions(span: scope_mod._Range, hosts: set[str], networks: set[str]) -> bool:
    def add_interval(first: Any, last: Any) -> None:
        for net in ipaddress.summarize_address_range(first, last):
            if net.num_addresses == 1:
                hosts.add(str(net.network_address))
            else:
                networks.add(str(net))

    if span.octets is None:
        add_interval(span.first, span.last)
        return True
    o0, o1, o2, o3 = span.octets
    if len(o0) == 1 and len(o1) == 1 and len(o2) == 1:
        a, b, c = next(iter(o0)), next(iter(o1)), next(iter(o2))
        for lo, hi in _contiguous_runs(o3):
            add_interval(ipaddress.IPv4Address(f"{a}.{b}.{c}.{lo}"), ipaddress.IPv4Address(f"{a}.{b}.{c}.{hi}"))
        return True
    if len(o0) == 1 and len(o1) == 1 and len(o3) == 256:
        a, b = next(iter(o0)), next(iter(o1))
        for lo, hi in _contiguous_runs(o2):
            add_interval(ipaddress.IPv4Address(f"{a}.{b}.{lo}.0"), ipaddress.IPv4Address(f"{a}.{b}.{hi}.255"))
        return True
    if len(o0) * len(o1) * len(o2) <= 256:
        runs3 = _contiguous_runs(o3)
        for a in sorted(o0):
            for b in sorted(o1):
                for c in sorted(o2):
                    for lo, hi in runs3:
                        add_interval(ipaddress.IPv4Address(f"{a}.{b}.{c}.{lo}"),
                                     ipaddress.IPv4Address(f"{a}.{b}.{c}.{hi}"))
        return True
    return False


def normalize_host(value: str) -> str | None:
    host = (value or "").strip().lower().rstrip(".")
    if not host:
        return None
    ip = _canonical_ip(host)
    if ip is not None:
        return str(ip)
    return host if _HOST_RE.match(host) else None


def normalize_url(value: str) -> str | None:
    try:
        parts = urlsplit((value or "").strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    host = normalize_host(parts.hostname)
    if host is None:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc += f":{port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", parts.query, ""))


@dataclass(frozen=True)
class _TargetSpan:
    start: int
    end: int
    hosts: frozenset[str]
    urls: frozenset[str]
    networks: frozenset[str]
    denied: frozenset[str] = frozenset()
    ruled_out: bool = False


def _parse_ip_or_net(raw: str) -> tuple[str, str] | None:
    if "/" in raw:
        try:
            net = ipaddress.ip_network(raw, strict=False)
        except ValueError:
            return None
        if net.num_addresses == 1:
            return "host", str(net.network_address)
        return "net", str(net)
    ip = _ip(raw)
    return ("host", str(ip)) if ip is not None else None


@lru_cache(maxsize=8192)
def _network(raw: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    return ipaddress.ip_network(raw, strict=False)


def _mapped_ipv4_network(raw: str) -> str | None:
    network = _network(raw)
    if network.version != 6 or not network.overlaps(_MAPPED_IPV4):
        return None
    if network.prefixlen <= 96:
        return "0.0.0.0/0"
    return f"{network.network_address.ipv4_mapped}/{network.prefixlen - 96}"


def _network_index(networks: Iterable[str]) -> dict[tuple[int, int], set[int]]:
    index: dict[tuple[int, int], set[int]] = {}
    for raw in networks:
        try:
            network = _network(raw)
        except ValueError:
            continue
        prefix = int(network.network_address) >> (network.max_prefixlen - network.prefixlen)
        index.setdefault((network.version, network.prefixlen), set()).add(prefix)
    return index


def _covered(raw: str, index: dict[tuple[int, int], set[int]]) -> bool:
    try:
        network = _network(raw)
    except ValueError:
        return False
    address = int(network.network_address)
    return any(version == network.version and length <= network.prefixlen
               and address >> (network.max_prefixlen - length) in prefixes
               for (version, length), prefixes in index.items())


def _occupy(occupied: bytearray, start: int, end: int) -> None:
    occupied[start:end] = b"\x01" * (end - start)


def _strip_brackets(raw: str) -> str:
    if raw.startswith("["):
        close = raw.find("]")
        if close != -1:
            return raw[1:close] + raw[close + 1:]
    return raw


def _url_list(raw: str, separator: re.Pattern[str]) -> tuple[set[str], set[str]]:
    hosts: set[str] = set()
    urls: set[str] = set()
    pieces: list[str] = []
    for piece in separator.split(raw):
        if separator is not _JOINED_URL:
            pieces.append(piece)
            continue
        head, mark, query = piece.partition("?") if "?" in piece.split("#", 1)[0] else piece.partition("#")
        *before, last = _JOINED_PATH_HOST.split(head)
        pieces.extend([*before, last + mark + query])
    for piece in pieces:
        url = normalize_url(piece)
        if url:
            urls.add(url)
            hosts.add(urlsplit(url).hostname or "")
            continue
        authority = re.split(r"[/?#]", piece.split("://", 1)[-1])[0].rpartition("@")[2]
        match = CIDR_RE.search(authority) or _DOMAIN_RE.search(authority)
        host = normalize_host(match.group(0).lstrip("*.")) if match else None
        if host:
            hosts.add(host)
    return hosts, urls


def _bare_host(word: str) -> str | None:
    word = word.lower()
    if (word in _NOT_HOSTS or word in _CONTRASTS or _POS_CUE.fullmatch(word) or _NEG_CUE.fullmatch(word)
            or re.fullmatch(_HOST_NOUN, word) or not re.search(r"[a-z]", word)):
        return None
    return normalize_host(word)


def _host_like(word: str) -> bool:
    return _bare_host(word) is not None and (word.lower() == "localhost" or bool(re.search(r"[\d.-]", word)))


def _chunk_names(chunk: list[re.Match[str]]) -> list[re.Match[str]]:
    first, last = 0, len(chunk) - 1
    while last > first and re.fullmatch(_HOST_NOUN, chunk[last].group(0), re.I):
        last -= 1
    while last > first and _SUBJECT_MODIFIER.fullmatch(chunk[first].group(0)):
        first += 1
    names = chunk[first:last + 1]
    if len(names) == 1 or all(name.group(0).startswith("\x01") or _host_like(name.group(0)) for name in names):
        return names
    return []


def _subject_names(tokens: list[re.Match[str]], floor: int, index: int, cue: str) -> list[re.Match[str]]:
    while index >= floor and tokens[index].group(0).lower() in _SUBJECT_ADVERBS:
        index -= 1
    copula = tokens[index].group(0).lower() if index >= floor else ""
    if copula in _COPULAS:
        index -= 1
    elif "n't" not in cue:
        return []
    names: list[re.Match[str]] = []
    nearest = 0
    chunk: list[re.Match[str]] = []
    clean = False
    for step in range(index, floor - 2, -1):
        token = tokens[step] if step >= floor else None
        word = token.group(0).lower() if token else ""
        joins = word in (",", "&", "and", "or")
        if token and not joins and word not in _CONTRASTS and word != "while" and re.match(r"[\x01\w]", word):
            chunk.append(token)
            continue
        if chunk:
            listed = _chunk_names(chunk[::-1])
            if not listed:
                break
            names.extend(listed)
            nearest = nearest or len(listed)
            chunk = []
        if not joins:
            clean = word != ":"
            break
    return names if clean or copula not in ("is", "remains", "stays") else names[:nearest]


def _skip_lead(masked: str, position: int) -> int:
    position = _BARE_OPEN.match(masked, position).end()
    while lead := _BARE_LEAD.match(masked, position):
        position = lead.end()
    return position


def _next_item(masked: str, position: int, limit: int) -> int | None:
    aside = _BARE_ASIDE.match(masked, position)
    if aside:
        position = aside.end()
    while True:
        separator = _BARE_SEPARATOR.match(masked, position)
        if separator.group(0).strip():
            return separator.end() + masked.startswith("\x02", separator.end())
        filler = _FILLER_WORD.match(masked, position) if position < limit else None
        if filler is None:
            return None
        word = filler.group(1).lower()
        if word == "\x01" or _host_like(word):
            return filler.start(1)
        if word in _CONTRASTS or _POS_CUE.fullmatch(word) or _NEG_CUE.fullmatch(word):
            return None
        position = filler.end()


def _bare_host_spans(text: str, spans: list[_TargetSpan]) -> list[_TargetSpan]:
    characters = list(text.replace("\n", "\x02"))
    for span in spans:
        characters[span.start:span.end] = "\x01" * (span.end - span.start)
    masked = "".join(characters)
    tokens = list(_SUBJECT_TOKEN.finditer(masked))
    starts = [token.start() for token in tokens]
    targets = {span.start: index for index, span in enumerate(spans)}
    found: dict[int, _TargetSpan] = {}
    visited: set[int] = set()

    def record(start: int, end: int, host: str | None, ruled_out: bool = False) -> None:
        if host and (ruled_out or start not in found):
            found[start] = _TargetSpan(start, end, frozenset(), frozenset(), frozenset(), frozenset({host}),
                                       ruled_out)

    cues = list(_NEG_CUE.finditer(masked))
    limits = [cue.start() for cue in cues[1:]] + [len(masked)]
    floor = 0
    for cue, limit in zip(cues, limits, strict=False):
        names = _subject_names(tokens, floor, bisect_left(starts, cue.start()) - 1, cue.group(0).lower())
        floor = bisect_left(starts, cue.end())
        for name in names:
            if name.start() in targets:
                index = targets[name.start()]
                spans[index] = replace(spans[index], ruled_out=True)
            else:
                record(name.start(), name.end(), _bare_host(name.group(0)), True)
        position = cue.end()
        if masked[position:position + 1] not in (" ", ":", "="):
            continue
        while True:
            position = _skip_lead(masked, position)
            token = _BARE_TOKEN.match(masked, position)
            if token is None or position in visited:
                break
            visited.add(position)
            word = token.group(0).lower()
            if word in _CONTRASTS or _POS_CUE.fullmatch(word) or _NEG_CUE.fullmatch(word):
                break
            tail = _BARE_TAIL.match(masked, token.end())
            named_like_host = word == "localhost" or bool(re.search(r"[\d.-]", word))
            if not word.startswith("\x01") and word not in _NOT_HOSTS:
                if not named_like_host and not _BARE_FOLLOW.match(masked, tail.end()) and tail.end() == token.end():
                    break
                host = normalize_host(word)
                record(token.start(), token.end(), host if host and re.search(r"[a-z]", host) else None)
            following = _next_item(masked, tail.end(), limit)
            if following is None:
                if not (named_like_host and masked.startswith(" ", tail.end())):
                    break
                following = tail.end() + 1
            position = following
    return list(found.values())


def _extract_target_spans(text: str) -> list[_TargetSpan]:
    text = text or ""
    spans: list[_TargetSpan] = []
    occupied = bytearray(len(text))
    for match in URL_RE.finditer(text):
        trimmed = match.group(0).rstrip(".,;)")
        if not trimmed:
            continue
        end = match.start() + len(trimmed)
        _occupy(occupied, match.start(), end)
        url = normalize_url(trimmed)
        listed, urls = _url_list(trimmed, _JOINED_URL if url else _URL_LIST_SPLIT)
        if not url:
            spans.append(_TargetSpan(match.start(), end, frozenset(listed), frozenset(urls), frozenset()))
            continue
        host = urlsplit(url).hostname
        spans.append(_TargetSpan(match.start(), end, frozenset({host}) if host else frozenset(),
                                 frozenset({url}), frozenset(), frozenset(listed)))
    for match in _IPV6_RE.finditer(text):
        if any(occupied[match.start():match.end()]):
            continue
        end = match.end()
        while end > match.start() and text[end - 1] in ".,;":
            end -= 1
        if end > match.start() and text[end - 1] == ":" and text[match.start():end] != "::":
            if not text[match.start():end].endswith("::"):
                end -= 1
        if end <= match.start():
            continue
        raw = text[match.start():end]
        parsed = _parse_ip_or_net(_strip_brackets(raw))
        if parsed is None:
            continue
        kind, value = parsed
        _occupy(occupied, match.start(), end)
        spans.append(_TargetSpan(match.start(), end,
                                 frozenset({value}) if kind == "host" else frozenset(),
                                 frozenset(),
                                 frozenset({value}) if kind == "net" else frozenset()))
    for match in CIDR_RE.finditer(text):
        if any(occupied[match.start():match.end()]):
            continue
        parsed = _parse_ip_or_net(match.group(0))
        if parsed is None:
            continue
        kind, value = parsed
        _occupy(occupied, *match.span())
        spans.append(_TargetSpan(match.start(), match.end(),
                                 frozenset({value}) if kind == "host" else frozenset(),
                                 frozenset(),
                                 frozenset({value}) if kind == "net" else frozenset()))
    for match in _DOMAIN_RE.finditer(text):
        if any(occupied[match.start():match.end()]):
            continue
        raw = match.group(0)
        host = normalize_host(raw.lstrip("*."))
        if not host:
            continue
        _occupy(occupied, *match.span())
        named = frozenset({host}) if domains_in(raw) else frozenset()
        spans.append(_TargetSpan(match.start(), match.end(), named, frozenset(), frozenset(), frozenset({host})))
    spans.extend(_bare_host_spans(text, spans))
    spans.sort(key=lambda span: span.start)
    return spans


def _extract_targets(text: str) -> tuple[set[str], set[str], set[str]]:
    hosts: set[str] = set()
    urls: set[str] = set()
    networks: set[str] = set()
    for span in _extract_target_spans(text or ""):
        hosts.update(span.hosts)
        urls.update(span.urls)
        networks.update(span.networks)
    return hosts, urls, networks


def _mask_targets(text: str) -> tuple[str, list[_TargetSpan]]:
    spans = _extract_target_spans(text)
    if not spans:
        return text, spans
    parts: list[str] = []
    last = 0
    for index, span in enumerate(spans):
        parts.append(text[last:span.start])
        parts.append(f"\x00{index}\x00")
        last = span.end
    parts.append(text[last:])
    return "".join(parts), spans


def _clause_targets(clause: str, spans: list[_TargetSpan],
                    negative: bool) -> tuple[set[str], set[str], set[str]]:
    hosts: set[str] = set()
    urls: set[str] = set()
    networks: set[str] = set()
    for match in _PLACEHOLDER_RE.finditer(clause):
        span = spans[int(match.group(1))]
        hosts.update(span.hosts)
        if negative:
            hosts.update(span.denied)
        urls.update(span.urls)
        networks.update(span.networks)
    return hosts, urls, networks


def _leading_connector(piece: str) -> tuple[str | None, str]:
    match = re.match(r"^(but|except|excepting|excluding|however|whereas|and|or|also|then|plus)\b[\s,]*",
                     piece, re.I)
    if not match:
        return None, piece
    return match.group(1).lower(), piece[match.end():].strip()


def _is_bare(clause: str) -> bool:
    rest = _PLACEHOLDER_RE.sub(" ", clause)
    rest = _BARE_FILLER.sub(" ", rest)
    return not re.sub(r"[\s,;.&:]+", "", rest)


def _classify_clause(clause: str, state: bool, connector: str | None) -> bool:
    if connector in ("except", "excepting", "excluding"):
        return True
    if _NEG_CUE.search(clause):
        return True
    if connector in ("but", "however", "whereas"):
        return False
    if _is_bare(clause):
        return state
    if _POS_CUE.search(clause):
        return False
    return state


def _with_bare_items(clause: str, spans: list[_TargetSpan], labelled: bool) -> str:
    hosts = {host for word in _BARE_TOKEN.findall(clause) if _host_like(word) and (host := _bare_host(word))}
    for item in _ITEM_SPLIT.split(clause) if labelled else ():
        if _PLACEHOLDER_RE.search(item):
            continue
        aside = _TRAILING_ASIDE.search(item)
        words = _BARE_TOKEN.findall(item[:aside.start()] if aside else item)
        while words and (words[-1].lower() in ("and", "or", "nor") or re.fullmatch(_HOST_NOUN, words[-1], re.I)):
            words.pop()
        hosts.update(host for host in map(_bare_host, words[-1:]) if host)
    if not hosts:
        return clause
    spans.append(_TargetSpan(0, 0, frozenset(), frozenset(), frozenset(), frozenset(hosts)))
    return f"{clause} \x00{len(spans) - 1}\x00"


def _ends_exclusion_list(sentence: str, item: bool, loose: bool, filled: bool) -> bool:
    text = _leading_connector(sentence.strip("#*_ \t"))[1]
    if _POSITIVE_LABEL.match(text):
        return True
    instruction = _POS_INSTRUCTION.search(text)
    if instruction and not (instruction.start() == 0 and _DESCRIPTION.match(text)):
        return True
    if item or _SUBHEADING.match(text):
        return False
    if text.endswith(":") and not filled:
        return False
    if sentence.startswith("#") or text.endswith(":") or _NARRATIVE.match(text):
        return True
    return not (loose or _is_bare(text) or text.startswith("\x00") or re.fullmatch(r"\w(?:[\w.-]*\w)?\W*", text))


def _sentence_clauses(sentence: str, output: list[tuple[str, bool]], spans: list[_TargetSpan],
                      state: bool = False, labelled: bool = False) -> bool:
    first = True
    parts = _CLAUSE_SPLIT.split(sentence)
    pending: str | None = None
    index = 0
    while index < len(parts):
        piece = parts[index] or ""
        connector = pending
        pending = parts[index + 1] if index + 1 < len(parts) else None
        index += 2
        piece = piece.strip()
        if not piece:
            continue
        leading, piece = _leading_connector(piece)
        if connector:
            connector = connector.lower()
        if leading:
            connector = leading
        for offset, clause in enumerate(_INSTRUCTION_BOUNDARY.split(piece)):
            clause = clause.strip()
            if not clause:
                continue
            boundary = connector if offset == 0 else None
            if labelled:
                positive = not _NEG_CUE.search(clause)
                labelled = not (positive and boundary in _CONTRASTS and _POS_INSTRUCTION.search(clause))
                negative = labelled and not (positive and not first and _LISTED_INSTRUCTION.match(clause))
            else:
                negative = _classify_clause(clause, state, boundary)
            if negative:
                clause = _with_bare_items(clause, spans, labelled)
            state = negative
            first = False
            output.append((clause, negative))
    return state or labelled


def _normalize_text(text: str) -> str:
    text = _CONTROL_RE.sub(" ", text or "").replace("\u2019", "'").replace("\u2018", "'")
    lines: list[str] = []
    for line in text.split("\n"):
        line = " ".join(line.split())
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines)


def _split_ruled_out(clauses: list[tuple[str, bool]], spans: list[_TargetSpan]) -> list[tuple[str, bool]]:
    out: list[tuple[str, bool]] = []
    for clause, negative in clauses:
        if not negative:
            ruled_out = [(match.group(0), True) for match in _PLACEHOLDER_RE.finditer(clause)
                         if spans[int(match.group(1))].ruled_out]
            if ruled_out:
                out.extend(ruled_out)
                clause = _PLACEHOLDER_RE.sub(
                    lambda match: " " if spans[int(match.group(1))].ruled_out else match.group(0), clause)
        out.append((clause, negative))
    return out


def _parse_clauses(text: str) -> tuple[list[tuple[str, bool]], list[_TargetSpan]]:
    text = _normalize_text(text)
    masked, spans = _mask_targets(text)
    out: list[tuple[str, bool]] = []
    listing = loose = filled = siblings = bulleted = gap = carried = False
    for line in masked.split("\n"):
        if not line.strip():
            gap = True
            continue
        marker = _LIST_MARKER.match(line)
        if gap and filled and not (marker and bulleted):
            listing = False
        gap = False
        for sentence in _SENTENCE_SPLIT.split(line[marker.end():] if marker else line):
            sentence = sentence.strip()
            if not sentence:
                continue
            item = bool(marker) and not siblings
            if listing and _ends_exclusion_list(sentence, item, loose, filled):
                listing = False
            cue = bool(_NEG_CUE.search(sentence))
            if not (listing or cue or "\x00" in sentence):
                out.append((sentence, False))
                carried = loose = filled = siblings = bulleted = False
                continue
            match = _LABELLED_EXCLUSIONS.search(sentence)
            if match:
                prefix = sentence[:match.start()].strip(" ,;#*_")
                if prefix:
                    _sentence_clauses(prefix, out, spans, listing, listing)
                suffix = sentence[match.end():].strip()
                listing = _sentence_clauses(suffix, out, spans, True, True) if suffix else True
                filled = bool(suffix)
                loose = not suffix or bool(_TRAILING_SEPARATOR.search(suffix))
                siblings = bool(marker and suffix)
                bulleted = carried = False
                continue
            heading = sentence.strip("#*_ \t")
            if (cue and heading.endswith(":")) or _LABEL_LINE.fullmatch(heading):
                _sentence_clauses(sentence, out, spans, listing)
                listing = loose = True
                filled = siblings = bulleted = carried = False
                continue
            state = _sentence_clauses(sentence, out, spans, listing, listing and not cue and not carried)
            trailing = bool(_TRAILING_SEPARATOR.search(sentence))
            if listing and not carried:
                filled = filled or not heading.endswith(":")
                bulleted = item
                listing = item or state
                loose = trailing or (loose and not marker)
            else:
                listing = carried = loose = filled = state and trailing
                siblings = bulleted = False
    return _split_ruled_out(out, spans), spans


def _clauses(text: str) -> list[tuple[str, bool]]:
    normalized = _normalize_text(text)
    clauses, spans = _parse_clauses(normalized)
    out: list[tuple[str, bool]] = []
    for clause, negative in clauses:
        restored = _PLACEHOLDER_RE.sub(
            lambda match: normalized[spans[int(match.group(1))].start:spans[int(match.group(1))].end],
            clause)
        out.append((restored, negative))
    return out


@dataclass
class Named:
    """Hosts, URLs and ranges the operator named in their own words or typed into the settings."""

    hosts: set[str] = field(default_factory=set)
    urls: set[str] = field(default_factory=set)
    networks: set[str] = field(default_factory=set)
    excluded_hosts: set[str] = field(default_factory=set)
    excluded_networks: set[str] = field(default_factory=set)
    exclusion_entries: set[str] = field(default_factory=set)
    unread: bool = False

    @classmethod
    def from_json(cls, data: Any) -> Named:
        data = data if isinstance(data, dict) else {}
        return cls(hosts=set(data.get("hosts") or []), urls=set(data.get("urls") or []),
                   networks=set(data.get("networks") or []),
                   excluded_hosts=set(data.get("excluded_hosts") or []),
                   excluded_networks=set(data.get("excluded_networks") or []),
                   exclusion_entries=set(data.get("exclusion_entries") or []),
                   unread=bool(data.get("unread")))

    def to_json(self) -> dict[str, Any]:
        return {"hosts": sorted(self.hosts), "urls": sorted(self.urls), "networks": sorted(self.networks),
                "excluded_hosts": sorted(self.excluded_hosts),
                "excluded_networks": sorted(self.excluded_networks),
                "exclusion_entries": sorted(self.exclusion_entries), "unread": self.unread}

    def _network_excluded(self, network: str, index: dict[tuple[int, int], set[int]] | None = None) -> bool:
        return self.unread or _covered(network, _network_index(self.excluded_networks) if index is None else index)

    def _is_excluded(self, host: str, index: dict[tuple[int, int], set[int]] | None = None) -> bool:
        if self.unread:
            return True
        host = (host or "").strip().lower().rstrip(".")
        if not host:
            return False
        if host in self.excluded_hosts or scope_mod.is_excluded(host, list(self.exclusion_entries)):
            return True
        ip = _canonical_ip(host)
        if ip is None:
            labels = host.split(".")
            if any(".".join(labels[start:]) in self.excluded_hosts for start in range(1, len(labels) - 1)):
                return True
            return len(labels) >= 2 and f"*.{labels[-1]}" in self.excluded_hosts
        canonical = str(ip)
        if canonical in self.excluded_hosts:
            return True
        if index is None:
            index = _network_index(self.excluded_networks)
        mapped = getattr(ip, "ipv4_mapped", None)
        return (mapped is not None and self._is_excluded(str(mapped), index)) or _covered(canonical, index)

    def _prune(self) -> None:
        index = _network_index(self.excluded_networks)
        self.hosts = {h for h in self.hosts if not self._is_excluded(h, index)}
        self.urls = {u for u in self.urls if not self._is_excluded(urlsplit(u).hostname or "", index)}
        self.networks = {n for n in self.networks if not self._network_excluded(n, index)}

    def _readable(self, text: str) -> bool:
        if len(text or "") > TEXT_CAP:
            self.unread = True
            self._prune()
        return not self.unread

    def _add_exclusions(self, hosts: set[str], networks: set[str]) -> None:
        for raw_host in hosts:
            if not raw_host:
                continue
            if raw_host.startswith("*."):
                self.excluded_hosts.add(raw_host)
                continue
            ip = _canonical_ip(raw_host)
            host = str(ip) if ip is not None else raw_host
            self.excluded_hosts.add(host)
            mapped = getattr(ip, "ipv4_mapped", None)
            if mapped is not None:
                self.excluded_hosts.add(str(mapped))
        self.excluded_networks.update(n for n in networks if n)
        for raw in networks:
            mapped_network = _mapped_ipv4_network(raw)
            if mapped_network:
                self.excluded_networks.add(mapped_network)
        if hosts or networks:
            self._prune()

    def exclude_values(self, values: Iterable[str]) -> None:
        excluded_hosts: set[str] = set()
        excluded_networks: set[str] = set()
        for raw in values:
            value = (raw or "").strip()
            if not value:
                continue
            self.exclusion_entries.add(value)
            if "://" in value:
                try:
                    raw_host = urlsplit(value).hostname or ""
                except ValueError:
                    raw_host = ""
                is_wildcard = raw_host.startswith("*.")
                host = normalize_host(raw_host.removeprefix("*."))
                if host:
                    excluded_hosts.add(host)
                    if is_wildcard and "." not in host and _ip(host) is None:
                        excluded_hosts.add(f"*.{host}")
                continue
            span = scope_mod._entry_range(value)
            if span is not None:
                _add_range_exclusions(span, excluded_hosts, excluded_networks)
                continue
            host_part = _host_part(value)
            is_wildcard = host_part.startswith("*.")
            host = normalize_host(host_part.removeprefix("*."))
            if host:
                excluded_hosts.add(host)
                if is_wildcard and "." not in host and _ip(host) is None:
                    excluded_hosts.add(f"*.{host}")
        self._add_exclusions(excluded_hosts, excluded_networks)
        self._prune()

    def exclude_text(self, text: str) -> None:
        if not self._readable(text):
            return
        clauses, spans = _parse_clauses(text)
        excluded_hosts: set[str] = set()
        excluded_networks: set[str] = set()
        for clause, negative in clauses:
            if not negative:
                continue
            hosts, _urls, networks = _clause_targets(clause, spans, negative)
            excluded_hosts.update(hosts)
            excluded_networks.update(networks)
        self._add_exclusions(excluded_hosts, excluded_networks)

    def add_text(self, text: str) -> None:
        if not self._readable(text):
            return
        clauses, spans = _parse_clauses(text)
        extracted = [(negative, _clause_targets(clause, spans, negative)) for clause, negative in clauses]
        excluded_hosts: set[str] = set()
        excluded_networks: set[str] = set()
        for negative, (hosts, _urls, networks) in extracted:
            if negative:
                excluded_hosts.update(hosts)
                excluded_networks.update(networks)
        self._add_exclusions(excluded_hosts, excluded_networks)
        index = _network_index(self.excluded_networks)
        for negative, (hosts, urls, networks) in extracted:
            if negative:
                continue
            for url in urls:
                host = urlsplit(url).hostname or ""
                if host and not self._is_excluded(host, index):
                    self.urls.add(url)
                    self.hosts.add(host)
            for host in hosts:
                if not self._is_excluded(host, index):
                    self.hosts.add(host)
            for net in networks:
                if not self._network_excluded(net, index):
                    self.networks.add(net)

    def add_values(self, values: Iterable[str]) -> None:
        for value in values:
            value = (value or "").strip()
            if not value:
                continue
            if "://" in value:
                self.add_text(value)
            elif "/" in value and _ip(value.split("/")[0]) is not None:
                self._add_ip_or_net(value)
            else:
                host = normalize_host(_host_part(value).removeprefix("*."))
                if host and not self._is_excluded(host):
                    self.hosts.add(host)

    def _add_ip_or_net(self, raw: str) -> None:
        parsed = _parse_ip_or_net(raw)
        if parsed is None:
            return
        kind, value = parsed
        if kind == "host":
            if not self._is_excluded(value):
                self.hosts.add(value)
        elif not self._network_excluded(value):
            self.networks.add(value)

    def excludes(self, host: str) -> bool:
        return self._is_excluded(host)

    def names_host(self, host: str) -> bool:
        return host in self.hosts and not self._is_excluded(host)

    def relates_to(self, target: str) -> bool:
        if self._is_excluded(target):
            return False
        if target in self.hosts:
            return True
        ip = _ip(target)
        if ip is not None:
            return any(ip in ipaddress.ip_network(n) for n in self.networks)
        return any(h.endswith("." + target) and target.count(".") >= 1 for h in self.hosts if _ip(h) is None)


@dataclass
class Budget:
    calls_used: int = 0
    calls_cap: int = DEFAULT_CALL_CAP
    cost_used: float = 0.0
    cost_cap: float = DEFAULT_COST_CAP

    def exhausted(self) -> str | None:
        if self.calls_used >= self.calls_cap:
            return (f"The footprinting budget for planning is used up ({self.calls_cap} lookups). Tell the operator, "
                    "and plan with what you have. Deeper work starts when they start the run.")
        if self.cost_cap and self.cost_used >= self.cost_cap:
            return (f"The planning cost cap (${self.cost_cap:.2f}) is reached, so no more lookups run. Tell the "
                    "operator, and plan with what you have.")
        return None

    def left(self) -> int:
        return max(0, self.calls_cap - self.calls_used)


@dataclass
class Probe:
    tool: str
    target: str
    command: str
    parse: Callable[[str], dict[str, Any]]


def refuse(message: str) -> dict[str, Any]:
    return {"error": message, "blocked": True}


def check(tool: str, args: dict[str, Any], named: Named, budget: Budget) -> Probe | dict[str, Any]:
    """Turn a planning tool call into a fixed, quoted command, or refuse it with the reason."""
    if tool not in FOOTPRINT_TOOLS:
        return refuse(NOT_PLANNING.format(tool=tool or "That tool"))
    extra = sorted(set(args) - _ARGS[tool])
    if extra:
        return refuse(f"{tool} takes only {', '.join(sorted(_ARGS[tool]))}; {', '.join(extra)} is not allowed "
                      "while planning (no custom ports, headers, bodies, credentials or wordlists).")
    if named.unread:
        return refuse(UNREAD_RULES)
    spent = budget.exhausted()
    if spent:
        return refuse(spent)
    if tool == "http_probe":
        return _http_probe(args, named)
    key = next(iter(_ARGS[tool]))
    raw = str(args.get(key) or "").strip()
    if "/" in raw or "*" in raw or "," in raw or " " in raw:
        return refuse(f"{tool} looks at one host at a time; ranges, lists and wildcards are not allowed while "
                      "planning.")
    host = normalize_host(raw)
    if host is None:
        return refuse(f"{raw or 'An empty value'} is not a valid host name or IP address.")
    if tool == "port_check":
        if not named.names_host(host):
            return _unnamed(host)
        return Probe(tool, host, port_check_command(host), parse_port_check)
    if not named.relates_to(host):
        return _unnamed(host)
    if tool == "dns_lookup":
        return Probe(tool, host, dns_command(host), parse_dns)
    if tool == "whois_lookup":
        return Probe(tool, host, whois_command(host), parse_whois)
    if _ip(host) is not None:
        return refuse("ct_lookup takes a domain name, not an IP address.")
    return Probe(tool, host, ct_command(host), lambda out, d=host: parse_ct(out, d))


def _unnamed(host: str) -> dict[str, Any]:
    return refuse(f"{host} was not named by the operator, so it is off limits while planning. Ask them whether "
                  "it belongs in scope before looking at it.")


def _http_probe(args: dict[str, Any], named: Named) -> Probe | dict[str, Any]:
    method = str(args.get("method") or "GET").strip().upper()
    if method not in ("GET", "HEAD"):
        return refuse(f"http_probe only sends GET or HEAD while planning, not {method}.")
    raw = str(args.get("url") or "").strip()
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        parts = urlsplit(raw)
    except ValueError:
        return refuse(f"{raw} is not a valid URL.")
    if parts.username or parts.password or "@" in parts.netloc:
        return refuse("http_probe does not send credentials while planning; remove them from the URL.")
    url = normalize_url(raw)
    if url is None:
        return refuse(f"{raw} is not a valid http or https URL.")
    host = urlsplit(url).hostname or ""
    if not named.names_host(host):
        return _unnamed(host)
    if url not in named.urls:
        port = urlsplit(url).port
        if port and port not in COMMON_WEB_PORTS:
            return refuse(f"Port {port} was not in a URL the operator gave. While planning, http_probe only "
                          f"uses the operator's URLs or the common web ports {', '.join(map(str, COMMON_WEB_PORTS))}.")
        path = urlsplit(url).path
        if urlsplit(url).query or path not in PROBE_PATHS:
            return refuse(f"While planning, http_probe only fetches the URLs the operator gave, or "
                          f"{', '.join(p for p in PROBE_PATHS if p)} on a host they named. {path} is not one of them.")
    return Probe("http_probe", host, http_command(url, method), parse_http)


def dns_command(host: str) -> str:
    q = shlex.quote(host)
    if _ip(host) is not None:
        return f"dig +short +time=3 +tries=1 -x {q} 2>&1 | head -n 20"
    return ("for t in A AAAA CNAME MX NS TXT; do echo \"== $t\"; "
            f"dig +short +time=3 +tries=1 -t \"$t\" {q} 2>&1 | head -n 20; done")


def whois_command(target: str) -> str:
    q = shlex.quote(target)
    kind = "ip" if _ip(target) is not None else "domain"
    return (f"if command -v whois >/dev/null 2>&1; then timeout 25 whois {q} 2>&1 | head -c {OUTPUT_CAP}; "
            f"else curl -s -m 20 https://rdap.org/{kind}/{q} | head -c {OUTPUT_CAP}; fi")


def ct_command(domain: str) -> str:
    url = shlex.quote(f"https://crt.sh/?q=%25.{domain}&output=json")
    return f"curl -s -m 25 {url} | head -c 400000"


def http_command(url: str, method: str) -> str:
    q = shlex.quote(url)
    ua = shlex.quote(_UA)
    if method == "HEAD":
        return f"curl -sS -k -m 15 -I -A {ua} {q} 2>&1 | head -c {OUTPUT_CAP}"
    body = "/tmp/rc-plan-body"
    return (f"curl -sS -k -m 15 --max-filesize 2000000 -A {ua} -D - -o {body} {q} 2>&1 | head -c {OUTPUT_CAP}; "
            f"echo; echo '== body'; head -c 30000 {body} 2>/dev/null; rm -f {body}")


def port_check_command(host: str) -> str:
    ports = " ".join(str(p) for p in COMMON_WEB_PORTS)
    return (f"h={shlex.quote(host)}; for p in {ports}; do "
            "if timeout 3 bash -c \"exec 3<>/dev/tcp/$h/$p\" 2>/dev/null; then echo \"$p open\"; "
            "else echo \"$p closed\"; fi; done")


def parse_dns(output: str) -> dict[str, Any]:
    records: dict[str, list[str]] = {}
    current = "PTR"
    for line in (output or "").splitlines():
        line = line.strip()
        if line.startswith("== "):
            current = line[3:].strip()
            continue
        if line and not line.startswith(";"):
            records.setdefault(current, []).append(line[:200])
    return {"records": {k: v[:10] for k, v in records.items() if v}}


def parse_whois(output: str) -> dict[str, Any]:
    keep = re.compile(r"^\s*(registrar|registrant (?:organization|country)|org(?:-?name|anization)?|netname|"
                      r"country|creation date|created|registry expiry date|name server|cidr|netrange|inet6?num|"
                      r"\"(?:name|handle|startAddress|endAddress|country)\")\s*[:=]", re.I)
    lines = [ln.strip()[:200] for ln in (output or "").splitlines() if keep.match(ln)]
    return {"summary": lines[:30] or [(output or "").strip()[:800]]}


def parse_ct(output: str, domain: str) -> dict[str, Any]:
    names: set[str] = set()
    for match in re.finditer(r'"name_value"\s*:\s*"([^"]+)"', output or ""):
        for name in match.group(1).replace("\\n", "\n").split("\n"):
            name = name.strip().lower().lstrip("*.")
            if name == domain or name.endswith("." + domain):
                names.add(name)
    ordered = sorted(names)
    return {"names": ordered[:80], "total": len(ordered),
            "note": "These names come from public certificate logs. They are not named by the operator, so "
                    "ask before treating any of them as a target."}


def parse_http(output: str) -> dict[str, Any]:
    text = output or ""
    head, _, body = text.partition("\n== body\n")
    blocks = [b for b in re.split(r"\r?\n\r?\n", head.strip()) if b.strip().upper().startswith("HTTP/")]
    last = blocks[-1] if blocks else head
    lines = last.splitlines()
    status = lines[0].strip() if lines else ""
    wanted = ("server", "x-powered-by", "location", "content-type", "set-cookie", "strict-transport-security",
              "content-security-policy", "x-frame-options", "via", "x-generator", "x-aspnet-version")
    headers: dict[str, str] = {}
    for ln in lines[1:]:
        name, sep, value = ln.partition(":")
        key = name.strip().lower()
        if sep and key in wanted:
            headers[key] = (headers.get(key, "") + "; " if key in headers else "") + value.strip()[:200]
    title = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    generator = re.search(r"<meta[^>]+name=[\"']generator[\"'][^>]+content=[\"']([^\"']+)", body, re.I)
    tech: list[str] = []
    for key in ("server", "x-powered-by", "x-generator"):
        if headers.get(key):
            tech.append(headers[key])
    if generator:
        tech.append(generator.group(1)[:80])
    lowered = body.lower()
    for marker, label in (("wp-content", "WordPress"), ("drupal", "Drupal"), ("joomla", "Joomla"),
                          ("__next", "Next.js"), ("ng-version", "Angular"), ("data-reactroot", "React"),
                          ("laravel", "Laravel"), ("csrfmiddlewaretoken", "Django")):
        if marker in lowered and label not in tech:
            tech.append(label)
    out: dict[str, Any] = {"status": status[:120], "headers": headers, "tech": tech[:10]}
    if title:
        out["title"] = re.sub(r"\s+", " ", title.group(1)).strip()[:200]
    if not status:
        out["error"] = text.strip()[:400]
    return out


def parse_port_check(output: str) -> dict[str, Any]:
    open_ports = []
    for line in (output or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == "open" and parts[0].isdigit():
            open_ports.append(int(parts[0]))
    return {"checked": list(COMMON_WEB_PORTS), "open": open_ports}


def result_text(result: dict[str, Any]) -> str:
    return json.dumps(result, default=str)[:OUTPUT_CAP]
