"""Parse a SKILL.md file into a Skill dataclass."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from redcell_core.logs import get_logger

logger = get_logger("skills.loader")

_FRONTMATTER = re.compile(r"^\ufeff?---[ \t]*\n(.*?)\n---[ \t]*(?:\n(.*))?$", re.DOTALL)
_BLOCK_SCALAR = re.compile(r"^[|>][0-9+-]{0,2}(?:\s+#.*)?$")
_DOUBLE_QUOTED = re.compile(r'^"((?:[^"\\]|\\.)*)"$')
_SINGLE_QUOTED = re.compile(r"^'((?:[^']|'')*)'$")
_LIST_ITEM = re.compile(r"""\s*(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*')\s*(?=,|\Z)|[^,]*""")
_LIST_KEYS = ("kinds", "keywords", "tools")
SESSION_KINDS = ("general", "network", "osint", "code", "mobile")


@dataclass
class Skill:
    """A single technique playbook."""

    name: str
    description: str
    kinds: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    body: str = ""
    path: Path | None = None
    builtin: bool = False
    public_targets_only: bool = False
    text: str = ""
    source: str = "builtin"
    enabled: bool = True
    overrides_builtin: bool = False
    customized: bool = False
    plugin_id: str | None = None
    plugin_name: str | None = None
    plugin_enabled: bool = True


class SkillError(ValueError):
    """A playbook document that cannot be parsed."""


def _unquote(raw: str) -> str:
    text = raw.strip()
    double = _DOUBLE_QUOTED.match(text)
    if double:
        return re.sub(r"\\(.)", lambda m: " " if m.group(1) in "nrt" else m.group(1), double.group(1))
    single = _SINGLE_QUOTED.match(text)
    if single:
        return single.group(1).replace("''", "'")
    return text


def _without_comment(text: str, quote: str = "") -> tuple[str, str]:
    """Drop a YAML comment: a `#` at the start or after a space, outside quotes and closed brackets.

    `quote` is the quote that is still open from the line before, if any. The one still open at the end of this
    line is returned with the text."""
    in_brackets = False
    last_close = text.rfind("]")
    item_start = True
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if (quote == '"' and ch == "\\") or (quote == "'" and text[i:i + 2] == "''"):
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'" and item_start:
            quote = ch
        elif ch == "#" and not (in_brackets and i < last_close) and (i == 0 or text[i - 1].isspace()):
            return text[:i].rstrip(), ""
        elif ch == "[" and i == 0:
            in_brackets = True
        elif ch == "]":
            in_brackets = False
        if not ch.isspace():
            item_start = ch in "[,"
        i += 1
    return text, quote


def _split_list(raw: str) -> list[str]:
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        parts = _split_bracket_items(text[1:-1])
    else:
        parts = text.split(",")
    return [item for item in (_unquote(part) for part in parts) if item]


def _split_bracket_items(text: str) -> list[str]:
    parts: list[str] = []
    start = 0
    while start <= len(text):
        item = _LIST_ITEM.match(text, start)
        parts.append(item.group())
        start = item.end() + 1
    return parts


def _flag(raw: object) -> bool:
    return str(raw or "").strip().lower() in ("true", "yes", "1", "on")


def _list_value(value: str, block: list[str]) -> list[str]:
    value, quote = _without_comment(value)
    items = [line for line in block if not line.startswith("#")]
    if not value and items and all(line == "-" or line.startswith("- ") for line in items):
        return [item for item in (_unquote(_without_comment(line[1:].strip())[0]) for line in items) if item]
    parts = [value]
    for line in block:
        line, quote = _without_comment(line, quote)
        parts.append(line)
    return _split_list(" ".join(part for part in parts if part))


def _text_value(value: str, block: list[str]) -> str:
    if _BLOCK_SCALAR.match(value):
        return " ".join(" ".join(block).split())
    parts: list[str] = []
    quote = ""
    for line in [value, *block]:
        line, still_open = _without_comment(line, quote)
        if line:
            parts.append(line)
        quote = still_open if parts and parts[0][0] in "\"'" else ""
    return _unquote(" ".join(parts))


def _parse_frontmatter(block: str) -> dict[str, object]:
    """Top-level keys only; lines indented deeper and list items belong to the key above them."""
    entries: list[tuple[str, str, list[str]]] = []
    top: int | None = None
    for line in block.splitlines():
        text = line.strip()
        if not text:
            continue
        indent = len(line) - len(line.lstrip())
        if top is None and not text.startswith("#"):
            top = indent
        if (top is not None and indent > top) or text == "-" or text.startswith("- "):
            if entries:
                entries[-1][2].append(text)
            continue
        if text.startswith("#") or ":" not in text:
            continue
        key, _, value = text.partition(":")
        entries.append((key.strip().lower(), value.strip(), []))

    fields: dict[str, object] = {}
    for key, value, lines in entries:
        if key in _LIST_KEYS:
            fields[key] = [v.lower() for v in _list_value(value, lines)]
        else:
            fields[key] = _text_value(value, lines)
    return fields


def split_frontmatter(text: str) -> tuple[dict[str, object], str]:
    """The frontmatter fields and the rest of a document. Without frontmatter, all of it is the rest."""
    match = _FRONTMATTER.match(text)
    if not match:
        return {}, text.removeprefix("\ufeff").strip()
    return _parse_frontmatter(match.group(1)), (match.group(2) or "").strip()


def parse_skill_text(text: str, *, default_name: str | None = None) -> Skill:
    """Parse playbook markdown, raising SkillError with a readable reason."""
    match = _FRONTMATTER.match(text)
    if not match:
        raise SkillError("playbook must start with a frontmatter block between --- lines")

    fields = _parse_frontmatter(match.group(1))
    body = (match.group(2) or "").strip()

    name = str(fields.get("name", "")).strip() or (default_name or "").strip()
    description = str(fields.get("description", "")).strip()
    if not name:
        raise SkillError("frontmatter is missing a name")
    if not description:
        raise SkillError("frontmatter is missing a description")
    if not body:
        raise SkillError("playbook body after the frontmatter is empty")

    return Skill(
        name=name,
        description=description,
        kinds=list(fields.get("kinds", []) or []),
        keywords=list(fields.get("keywords", []) or []),
        tools=list(fields.get("tools", []) or []),
        body=body,
        public_targets_only=_flag(fields.get("public_targets_only")),
        text=text,
    )


def parse_skill(path: Path, *, builtin: bool = False) -> Skill | None:
    """Parse a SKILL.md file, returning None (and logging) if malformed."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("skill unreadable: %s (%s)", path, exc)
        return None

    try:
        skill = parse_skill_text(text)
    except SkillError as exc:
        logger.warning("skill skipped: %s (%s)", path, exc)
        return None

    unknown = [k for k in skill.kinds if k not in SESSION_KINDS]
    if unknown:
        logger.warning(
            "skill %s has unknown kinds: %s (allowed: %s)",
            path,
            ", ".join(unknown),
            ", ".join(SESSION_KINDS),
        )
    skill.path = path
    skill.builtin = builtin
    skill.source = "builtin" if builtin else "directory"
    return skill
