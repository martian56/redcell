"""Split a long playbook into its sections, so an executor can ask for the one it needs."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .loader import Skill

SECTION_CHARS = 6000
_MIN_SHARE = 600
_TITLE_CHARS = 120
_LIST_CHARS = 4000
_LINE_CHARS = 500
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+([^\s].*)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class Section:
    number: int
    level: int
    title: str
    start: int
    end: int


def _key(text: object) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "")[:_LINE_CHARS].lower()).strip()


def _title(text: str) -> str:
    text = text.rstrip()
    bare = text.rstrip("#")
    return bare.rstrip() if bare != text and bare[-1:].isspace() else text


def sections(body: str) -> list[Section]:
    """The Markdown headings of a text outside code blocks. A section ends at the next heading of its level or above."""
    heads: list[tuple[int, str, int]] = []
    fence = ""
    at = 0
    for line in body.split("\n"):
        mark = _FENCE.match(line[:_LINE_CHARS])
        if fence:
            if mark and mark.group(1).startswith(fence) and not mark.group(2).strip():
                fence = ""
        elif mark:
            fence = mark.group(1)
        else:
            head = _HEADING.match(line[:_LINE_CHARS])
            if head:
                heads.append((len(head.group(1)), _title(head.group(2)), at))
        at += len(line) + 1
    ends = [len(body)] * len(heads)
    open_heads: list[int] = []
    for i, (level, _, start) in enumerate(heads):
        while open_heads and heads[open_heads[-1]][0] >= level:
            ends[open_heads.pop()] = start
        open_heads.append(i)
    return [Section(i + 1, level, title, start, ends[i]) for i, (level, title, start) in enumerate(heads)]


def _outline(found: list[Section], limit: int) -> str:
    """Numbered headings within `limit` characters, dropping the deepest levels first."""
    lines: list[str] = []
    for deepest in sorted({s.level for s in found}, reverse=True):
        lines = [f"[{s.number}] {s.title[:_TITLE_CHARS]}" for s in found if s.level <= deepest]
        if sum(len(line) + 1 for line in lines) <= limit:
            break
    kept: list[str] = []
    room = limit
    for line in lines:
        room -= len(line) + 1
        if room < 0:
            break
        kept.append(line)
    return "\n".join(kept)


def shorten(block: str, body_start: int, skill: Skill, share: int) -> str:
    """The opening part of a rendered playbook and the list of its sections, within `share` characters."""
    if share < _MIN_SHARE:
        return block[:share].rstrip()
    outline = _outline(sections(skill.body), share // 3)
    note = ("\n\n[This playbook goes on. Its text stops here at character {shown} of {total}. Use read_playbook to "
            "read a section, or to read on from an offset.")
    note += f" Sections:\n{outline}]" if outline else "]"
    total = len(skill.body)
    room = share - len(note.format(shown=total, total=total))
    opening = block[:room].rstrip()
    return opening + note.format(shown=max(0, len(opening) - body_start), total=total)


def _find(found: list[Section], wanted: str) -> Section | None:
    key = _key(wanted)
    if not key:
        return None
    exact = next((s for s in found if _key(s.title) == key), None)
    if exact:
        return exact
    number, _, rest = key.partition(" ")
    if number.isascii() and number.isdigit() and len(number) < 7 and 1 <= int(number) <= len(found):
        section = found[int(number) - 1]
        if _key(section.title).startswith(rest):
            return section
    return next((s for s in found if key in _key(s.title)), None)


def read_section(skills: list[Skill], playbook: object, section: object = None, offset: object = None) -> dict:
    """Part of an attached playbook, at most `SECTION_CHARS` long. Reads only the text already loaded."""
    skill = next((s for s in skills if _key(s.name) == _key(playbook)), None)
    if skill is None:
        return {"error": "that playbook is not attached to you", "attached": [s.name for s in skills]}
    found = sections(skill.body)
    out: dict = {"playbook": skill.name}
    text = skill.body
    if str(section or "").strip():
        match = _find(found, str(section))
        if match is None:
            return {"error": "the playbook has no such section", "sections": _outline(found, _LIST_CHARS)}
        out["section"] = match.title
        text = skill.body[match.start:match.end].rstrip()
    else:
        out["sections"] = _outline(found, _LIST_CHARS)
    try:
        start = max(0, int(offset or 0))
    except (TypeError, ValueError, OverflowError):
        start = 0
    out["text"] = text[start:start + SECTION_CHARS]
    if start + SECTION_CHARS < len(text):
        out["next_offset"] = start + SECTION_CHARS
        out["total"] = len(text)
    return out
