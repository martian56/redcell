"""Decide whether a finding being recorded restates one already on record."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .cwe import normalize_cwe_id

APP_WIDE = "app"
ENDPOINT = "endpoint"
FORM = "form"


@dataclass(frozen=True)
class Family:
    name: str
    reach: str
    cwes: frozenset[str]
    pattern: re.Pattern[str]


def _family(name: str, reach: str, cwes: tuple[int, ...], pattern: str) -> Family:
    return Family(name, reach, frozenset(f"CWE-{c}" for c in cwes), re.compile(pattern, re.I))


FAMILIES: tuple[Family, ...] = (
    _family("sqli", ENDPOINT, (89, 564, 943), r"\bsql\s*-?\s*injection|\bsqli\b|\bnosql\s*injection"),
    _family("xss", ENDPOINT, (79, 80, 83, 87), r"\bxss\b|cross[\s-]*site[\s-]*scripting"),
    _family("cmdi", ENDPOINT, (77, 78), r"command[\s-]*injection|\bos[\s-]*command|\bcmdi\b"),
    _family("traversal", ENDPOINT, (22, 23, 35, 98), r"path[\s-]*traversal|directory[\s-]*traversal|\blfi\b|\brfi\b|"
            r"file[\s-]*inclusion"),
    _family("upload", ENDPOINT, (434,), r"file[\s-]*upload|unrestricted[\s-]*upload|web[\s-]*shell|\bwebshell"),
    _family("ssrf", ENDPOINT, (918,), r"\bssrf\b|server[\s-]*side[\s-]*request[\s-]*forgery"),
    _family("xxe", ENDPOINT, (611,), r"\bxxe\b|xml[\s-]*external[\s-]*entit"),
    _family("ssti", ENDPOINT, (1336,), r"\bssti\b|template[\s-]*injection"),
    _family("deserialization", ENDPOINT, (502,), r"deseriali[sz]ation"),
    _family("idor", ENDPOINT, (639, 566), r"\bidor\b|insecure[\s-]*direct[\s-]*object"),
    _family("redirect", ENDPOINT, (601,), r"open[\s-]*redirect"),
    _family("jwt", APP_WIDE, (347, 345, 1270, 757), r"\bjwt\b|json[\s-]*web[\s-]*token|alg\s*[:=]?\s*['\"]?none"),
    _family("session", APP_WIDE, (384, 613, 614, 1004, 565), r"session[\s-]*fixation|httponly|secure[\s-]*flag|"
            r"session[\s-]*(?:cookie|timeout|expir)"),
    _family("csrf", FORM, (352,), r"\bcsrf\b|cross[\s-]*site[\s-]*request[\s-]*forgery"),
    _family("bruteforce", FORM, (307,), r"brute[\s-]*forc|rate[\s-]*limit|account[\s-]*lockout"),
    _family("cors", APP_WIDE, (942,), r"\bcors\b|cross[\s-]*origin[\s-]*resource"),
    _family("headers", APP_WIDE, (693, 1021), r"security[\s-]*headers?|clickjacking|content[\s-]*security[\s-]*policy|"
            r"\bhsts\b|x-frame-options"),
    _family("dirlisting", APP_WIDE, (548,), r"directory[\s-]*listing|directory[\s-]*index"),
)

_BY_NAME = {f.name: f for f in FAMILIES}


def _kinds(**patterns: str) -> dict[str, re.Pattern[str]]:
    return {name: re.compile(pattern, re.I) for name, pattern in patterns.items()}


_KINDS: dict[str, dict[str, re.Pattern[str]]] = {
    "jwt": _kinds(
        forged=r"\balg\w*\W{0,3}none\b|\bnone\W{0,2}alg|algorithm[\s-]*confusion|\bunsigned\b|"
               r"signature[\s-]*(?:is\s+|are\s+)?(?:not|never|bypass|verif|valid)",
        secret=r"(?:weak|guess|default|hard[\s-]*coded|crack|brute|short|leak|predict)[^.;]{0,30}\b(?:secret|key)|"
               r"\b(?:secret|key)\b[^.;]{0,30}(?:weak|guess|default|hard[\s-]*coded|crack|brute|short|leak|predict)",
        expiry=r"expir|\bexp\b"),
    "session": _kinds(fixation=r"fixation", httponly=r"http[\s-]*only", secure=r"\bsecure\b", samesite=r"same[\s-]*site",
                      expiry=r"timeout|expir|log[\s-]*out|invalidat"),
    "bruteforce": _kinds(
        code=r"\botp\b|\b[2m]fa\b|one[\s-]*time|two[\s-]*factor|\bpin\b|(?:verification|sms|security)[\s-]*code",
        reset=r"\breset\b|forgot", signup=r"regist|sign[\s-]*up",
        login=r"log[\s-]*in|sign[\s-]*in|credential|password|lockout"),
    "headers": _kinds(frame=r"clickjack|x-frame-options|frame-ancestors", hsts=r"\bhsts\b|strict-transport",
                      csp=r"\bcsp\b|content[\s-]*security[\s-]*policy"),
}
_ONE_KIND = {"bruteforce"}
_CWE_KIND = {"CWE-384": ("session", "fixation"), "CWE-1004": ("session", "httponly"),
             "CWE-614": ("session", "secure"), "CWE-613": ("session", "expiry"), "CWE-1021": ("headers", "frame")}

_QUERY_NAME_RE = re.compile(r"[?&]([\w.\[\]-]+)=")
_QUOTED_PARAM_RE = re.compile(r"[`'\"]([\w.\[\]-]+)[`'\"]\s+(?:\w+\s+)?param|\bparam(?:eter)?s?:?\s+[`'\"]([\w.\[\]-]+)[`'\"]", re.I)
_NAMED_PARAM_RE = re.compile(r"\b([\w-]+)\s+(?:(?:get|post|query|url|body|form|json)\s+)?param(?:eter)?\b", re.I)
_TITLE_PATH_RE = re.compile(r"(?<![\w:/.<])/[\w.~-]+(?:/[\w.~-]+)*")
_NOT_A_PARAM = frozenset({
    "a", "an", "the", "this", "that", "one", "any", "all", "each", "some", "via", "in", "on", "of", "through", "by", "to",
    "get", "post", "put", "query", "url", "uri", "body", "form", "json", "http", "request", "input", "string", "path",
    "user-supplied", "supplied", "controlled", "user-controlled", "unsanitized", "unsanitised", "unvalidated",
    "unescaped", "vulnerable", "hidden", "multiple", "several", "same", "injectable", "reflected", "affected",
})
_ROLLUP_MIN = 3


def cwe_family(cwe) -> str | None:
    norm = normalize_cwe_id(cwe)
    if not norm:
        return None
    for fam in FAMILIES:
        if norm in fam.cwes:
            return fam.name
    return None


def title_families(title: str | None) -> set[str]:
    text = title or ""
    return {f.name for f in FAMILIES if f.pattern.search(text)}


def families(title: str | None, cwe) -> set[str]:
    found = title_families(title)
    by_cwe = cwe_family(cwe)
    if by_cwe:
        found.add(by_cwe)
    return found


def is_rollup(title: str | None) -> bool:
    return len(title_families(title)) >= _ROLLUP_MIN


def _norm_title(title: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).split())


def split_location(canonical: str) -> tuple[str, str]:
    text = re.split(r"[?#]", canonical, maxsplit=1)[0].rstrip("/")
    if text.startswith("/"):
        return "", text
    authority, sep, path = text.partition("/")
    return authority, (sep + path).rstrip("/")


def _params(title: str, query: str) -> frozenset[str]:
    """The parameters a finding is about, lower case. Empty when nothing names one."""
    named = {m.lower() for m in _QUERY_NAME_RE.findall(title)}
    named |= {(a or b).lower() for a, b in _QUOTED_PARAM_RE.findall(title)}
    if named:
        return frozenset(named)
    sent = {m.lower() for m in _QUERY_NAME_RE.findall(query)} - {"submit"}
    loose = {m.lower() for m in _NAMED_PARAM_RE.findall(title)} - _NOT_A_PARAM
    return frozenset(loose & sent or loose | sent)


def _title_kinds(title: str, cwe: str | None) -> frozenset[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for family, patterns in _KINDS.items():
        hits = [(family, kind) for kind, pattern in patterns.items() if pattern.search(title)]
        found.update(hits[:1] if family in _ONE_KIND else hits)
    hinted = _CWE_KIND.get(cwe or "")
    if hinted and not any(family == hinted[0] for family, _ in found):
        found.add(hinted)
    return frozenset(found)


def _same_host(a: tuple[str, str], b: tuple[str, str]) -> bool:
    return bool(a[0]) and a[0] == b[0]


def _same_endpoint(a: tuple[str, str], b: tuple[str, str]) -> bool:
    return _same_host(a, b) and a[1] == b[1]


@dataclass(frozen=True)
class Candidate:
    title: str
    location: tuple[str, str]
    cwe: str | None
    families: frozenset[str]
    params: frozenset[str] = frozenset()
    kinds: frozenset[tuple[str, str]] = frozenset()


def resolve(location: tuple[str, str], default_host: str = "") -> tuple[str, str]:
    if location[0] or not default_host:
        return location
    return default_host, location[1]


def candidate(title: str | None, canonical_location: str, cwe, default_host: str = "") -> Candidate:
    title, norm = title or "", normalize_cwe_id(cwe)
    host, path = resolve(split_location(canonical_location), default_host)
    named = set(_TITLE_PATH_RE.findall(title))
    if not path and len(named) == 1:
        path = named.pop().lower().rstrip("/.")
    return Candidate(title, (host, path), norm, frozenset(families(title, cwe)),
                     _params(title, canonical_location), _title_kinds(title, norm))


def _apart(name: str, new: Candidate, old: Candidate) -> bool:
    """Both belong to one family, but they name different kinds of it or different parameters."""
    a, b = ({kind for family, kind in c.kinds if family == name} for c in (new, old))
    if a and b and not a & b:
        return True
    return bool(_BY_NAME[name].reach == ENDPOINT and new.params and old.params and not new.params & old.params)


def _same_place(name: str, a: tuple[str, str], b: tuple[str, str]) -> bool:
    reach = _BY_NAME[name].reach
    return reach == APP_WIDE or a[1] == b[1] or (reach == FORM and not (a[1] and b[1]))


def matches(new: Candidate, old: Candidate) -> bool:
    if not _same_host(new.location, old.location):
        return False
    shared = new.families & old.families
    alike = {name for name in shared if not _apart(name, new, old)}
    if shared and not alike:
        return False
    if new.cwe and new.cwe == old.cwe and new.location == old.location:
        return True
    new_cwe, old_cwe = cwe_family(new.cwe), cwe_family(old.cwe)
    if new_cwe and old_cwe and new_cwe != old_cwe:
        return False
    if _norm_title(new.title) == _norm_title(old.title) and _same_endpoint(new.location, old.location):
        return True
    if is_rollup(new.title) != is_rollup(old.title):
        return False
    return any(_same_place(name, new.location, old.location) for name in alike)


def covers(name: str, where: tuple[str, str], old: Candidate) -> bool:
    if name not in old.families or is_rollup(old.title) or not _same_host(where, old.location):
        return False
    return not where[1] or _same_place(name, where, old.location)
