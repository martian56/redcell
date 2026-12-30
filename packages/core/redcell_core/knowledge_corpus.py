"""Parse standards corpora (ATT&CK, WSTG, ASVS, generic JSONL) into knowledge records."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

ATTACK_SOURCE = "mitre-attack"
WSTG_SOURCE = "owasp-wstg"
ASVS_SOURCE = "owasp-asvs"
ATTACK_LICENSE = "MITRE ATT&CK Terms of Use"
OWASP_LICENSE = "CC BY-SA 4.0"
MAX_BODY = 1500

_CITATION = re.compile(r"\s*\(Citation:[^)]*\)")
_SPACE = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n{3,}")


@dataclass
class CorpusRecord:
    source: str
    external_id: str
    title: str
    body: str
    tags: list[str] = field(default_factory=list)
    url: str | None = None
    license: str | None = None

    @property
    def content(self) -> str:
        head = f"{self.external_id} {self.title}".strip()
        return f"{head}: {self.body}" if self.body else head


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _trim(text: str, limit: int = MAX_BODY) -> str:
    text = _BLANKS.sub("\n\n", _SPACE.sub(" ", text)).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    return f"{cut}..."


def _tags(*values: Any) -> list[str]:
    out: list[str] = []
    for v in values:
        t = _text(v)
        if t and t not in out:
            out.append(t)
    return out


def load_attack(bundle: Any, source: str = ATTACK_SOURCE, license: str | None = ATTACK_LICENSE) -> list[CorpusRecord]:
    objects = bundle.get("objects") if isinstance(bundle, dict) else bundle
    if not isinstance(objects, list):
        return []
    records: list[CorpusRecord] = []
    for obj in objects:
        try:
            if not isinstance(obj, dict) or obj.get("type") != "attack-pattern":
                continue
            if obj.get("revoked") or obj.get("x_mitre_deprecated"):
                continue
            ref = next(
                (r for r in obj.get("external_references") or []
                 if isinstance(r, dict) and r.get("source_name") == "mitre-attack" and _text(r.get("external_id"))),
                None,
            )
            title = _text(obj.get("name"))
            if ref is None or not title:
                continue
            eid = _text(ref["external_id"])
            phases = [p.get("phase_name") for p in obj.get("kill_chain_phases") or [] if isinstance(p, dict)]
            platforms = [p for p in obj.get("x_mitre_platforms") or [] if isinstance(p, str)]
            records.append(CorpusRecord(
                source=source,
                external_id=eid,
                title=title,
                body=_trim(_CITATION.sub("", _text(obj.get("description")))),
                tags=_tags(eid, *phases, *platforms),
                url=_text(ref.get("url")) or None,
                license=license,
            ))
        except Exception:
            continue
    return records


def load_wstg(checklist: Any, source: str = WSTG_SOURCE, license: str | None = OWASP_LICENSE) -> list[CorpusRecord]:
    categories = checklist.get("categories") if isinstance(checklist, dict) else None
    if not isinstance(categories, dict):
        return []
    records: list[CorpusRecord] = []
    for cat_name, cat in categories.items():
        if not isinstance(cat, dict):
            continue
        for test in cat.get("tests") or []:
            try:
                if not isinstance(test, dict):
                    continue
                eid = _text(test.get("id"))
                title = _text(test.get("name"))
                if not eid or not title:
                    continue
                objectives = [o.strip().rstrip(".") for o in test.get("objectives") or [] if _text(o)]
                body = ". ".join(objectives) + ("." if objectives else "")
                records.append(CorpusRecord(
                    source=source,
                    external_id=eid,
                    title=title,
                    body=_trim(body),
                    tags=_tags(eid, cat_name, cat.get("id")),
                    url=_text(test.get("reference")) or None,
                    license=license,
                ))
            except Exception:
                continue
    return records


_ASVS_ID = ("req_id", "Shortcode", "shortcode", "id", "ID", "Requirement ID", "Req ID")
_ASVS_DESC = ("req_description", "Description", "description", "Requirement", "requirement", "Verification Requirement")
_ASVS_CHAPTER = ("chapter_name", "Chapter", "chapter", "Chapter Name", "ChapterName")
_ASVS_SECTION = ("section_name", "Section", "section", "Section Name", "SectionName")
_ASVS_LEVELS = (
    ("L1", ("level1", "L1", "Level 1", "level_1", "l1")),
    ("L2", ("level2", "L2", "Level 2", "level_2", "l2")),
    ("L3", ("level3", "L3", "Level 3", "level_3", "l3")),
)


def _first(row: dict, keys: Iterable[str]) -> str:
    for k in keys:
        v = row.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(v)
        t = _text(v)
        if t:
            return t
    return ""


def _flag(value: Any) -> bool:
    if isinstance(value, dict):
        return _flag(value.get("Required", value.get("required")))
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    t = _text(value).lower()
    return bool(t) and t not in ("0", "false", "no", "n", "-", "none")


def _asvs_level(row: dict) -> str:
    raw = row.get("L") if "L" in row else row.get("level")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return f"L{int(raw)}"
    t = _text(raw).upper()
    if t in ("1", "2", "3"):
        return f"L{t}"
    return t if t in ("L1", "L2", "L3") else ""


def _asvs_rows(data: Any, chapter: str = "", section: str = "", depth: int = 0) -> Iterable[tuple[dict, str, str]]:
    if depth > 4:
        return
    if isinstance(data, dict):
        items = next((data[k] for k in ("requirements", "Requirements", "items", "Items") if isinstance(data.get(k), list)), None)
        if items is None:
            yield data, chapter, section
            return
        name = _text(data.get("Name") or data.get("name"))
        if name and depth == 1:
            chapter = name
        elif name and depth >= 2:
            section = name
        for item in items:
            yield from _asvs_rows(item, chapter, section, depth + 1)
    elif isinstance(data, list):
        for item in data:
            yield from _asvs_rows(item, chapter, section, depth + 1)


def load_asvs(data: Any, source: str = ASVS_SOURCE, license: str | None = OWASP_LICENSE) -> list[CorpusRecord]:
    records: list[CorpusRecord] = []
    for row, chapter, section in _asvs_rows(data):
        try:
            eid = _first(row, _ASVS_ID)
            desc = _first(row, _ASVS_DESC)
            if not eid or not desc:
                continue
            chapter_name = _first(row, _ASVS_CHAPTER) or chapter
            section_name = _first(row, _ASVS_SECTION) or section
            levels = [lv for lv, keys in _ASVS_LEVELS if any(_flag(row.get(k)) for k in keys)]
            single = _asvs_level(row)
            if single and single not in levels:
                levels.append(single)
            cwe = _first(row, ("cwe", "CWE"))
            records.append(CorpusRecord(
                source=source,
                external_id=eid,
                title=section_name or chapter_name or "Requirement",
                body=_trim(desc),
                tags=_tags(eid, chapter_name, section_name, *levels, f"CWE-{cwe}" if cwe.isdigit() else cwe),
                url=None,
                license=license,
            ))
        except Exception:
            continue
    return records


def load_jsonl(lines: str | Iterable[str], source: str, license: str | None = None,
               skipped: list[int] | None = None) -> list[CorpusRecord]:
    if isinstance(lines, str):
        lines = lines.splitlines()
    if skipped is None:
        skipped = []
    records: list[CorpusRecord] = []
    for number, line in enumerate(lines, start=1):
        try:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                skipped.append(number)
                continue
            eid = _first(obj, ("id",))
            title = _text(obj.get("title"))
            if not eid or not title:
                skipped.append(number)
                continue
            tags = obj.get("tags") if isinstance(obj.get("tags"), list) else []
            records.append(CorpusRecord(
                source=source,
                external_id=eid,
                title=title,
                body=_trim(_text(obj.get("body"))),
                tags=_tags(eid, *tags),
                url=_text(obj.get("url")) or None,
                license=license,
            ))
        except Exception:
            skipped.append(number)
            continue
    return records
