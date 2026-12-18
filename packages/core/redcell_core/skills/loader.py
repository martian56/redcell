"""Parse a SKILL.md file into a Skill dataclass."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from redcell_core.logs import get_logger

logger = get_logger("skills.loader")

_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_LIST_KEYS = ("kinds", "keywords", "tools")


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


class SkillError(ValueError):
    """A playbook document that cannot be parsed."""


def _split_list(raw: str) -> list[str]:
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [item.strip() for item in text.split(",") if item.strip()]


def _flag(raw: object) -> bool:
    return str(raw or "").strip().lower() in ("true", "yes", "1", "on")


def _parse_frontmatter(block: str) -> dict[str, object]:
    fields: dict[str, object] = {}
    for line in block.splitlines():
        line = line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key in _LIST_KEYS:
            fields[key] = [v.lower() for v in _split_list(value)]
        else:
            fields[key] = value
    return fields


def parse_skill_text(text: str, *, default_name: str | None = None) -> Skill:
    """Parse playbook markdown, raising SkillError with a readable reason."""
    match = _FRONTMATTER.match(text)
    if not match:
        raise SkillError("playbook must start with a frontmatter block between --- lines")

    fields = _parse_frontmatter(match.group(1))
    body = match.group(2).strip()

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
    except OSError as exc:
        logger.warning("skill unreadable: %s (%s)", path, exc)
        return None

    try:
        skill = parse_skill_text(text)
    except SkillError as exc:
        logger.warning("skill skipped: %s (%s)", path, exc)
        return None

    skill.path = path
    skill.builtin = builtin
    skill.source = "builtin" if builtin else "directory"
    return skill
