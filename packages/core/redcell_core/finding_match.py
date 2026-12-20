"""Decide whether a finding being recorded restates one already on record."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .cwe import normalize_cwe_id

APP_WIDE = "app"
ENDPOINT = "endpoint"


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
    _family("csrf", APP_WIDE, (352,), r"\bcsrf\b|cross[\s-]*site[\s-]*request[\s-]*forgery"),
    _family("bruteforce", APP_WIDE, (307,), r"brute[\s-]*forc|rate[\s-]*limit|account[\s-]*lockout"),
    _family("cors", APP_WIDE, (942,), r"\bcors\b|cross[\s-]*origin[\s-]*resource"),
    _family("headers", APP_WIDE, (693, 1021), r"security[\s-]*headers?|clickjacking|content[\s-]*security[\s-]*policy|"
            r"\bhsts\b|x-frame-options"),
    _family("dirlisting", APP_WIDE, (548,), r"directory[\s-]*listing|directory[\s-]*index"),
)

_BY_NAME = {f.name: f for f in FAMILIES}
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


def resolve(location: tuple[str, str], default_host: str = "") -> tuple[str, str]:
    if location[0] or not default_host:
        return location
    return default_host, location[1]


def candidate(title: str | None, canonical_location: str, cwe, default_host: str = "") -> Candidate:
    return Candidate(title or "", resolve(split_location(canonical_location), default_host), normalize_cwe_id(cwe),
                     frozenset(families(title, cwe)))


def matches(new: Candidate, old: Candidate) -> bool:
    if not _same_host(new.location, old.location):
        return False
    if new.cwe and new.cwe == old.cwe and new.location == old.location:
        return True
    new_cwe, old_cwe = cwe_family(new.cwe), cwe_family(old.cwe)
    if new_cwe and old_cwe and new_cwe != old_cwe:
        return False
    if _norm_title(new.title) == _norm_title(old.title) and _same_endpoint(new.location, old.location):
        return True
    shared = new.families & old.families
    if not shared:
        return False
    if is_rollup(new.title) != is_rollup(old.title):
        return False
    for name in shared:
        fam = _BY_NAME[name]
        if fam.reach == APP_WIDE and _same_host(new.location, old.location):
            return True
        if _same_endpoint(new.location, old.location):
            return True
    return False


def covers(name: str, where: tuple[str, str], old: Candidate) -> bool:
    if name not in old.families or is_rollup(old.title) or not _same_host(where, old.location):
        return False
    return _BY_NAME[name].reach == APP_WIDE or not where[1] or where[1] == old.location[1]
