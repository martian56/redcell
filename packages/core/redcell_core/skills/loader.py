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


def parse_skill(path: Path, *, builtin: bool = False) -> Skill | None:
    """Parse a SKILL.md file, returning None (and logging) if malformed."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("skill unreadable: %s (%s)", path, exc)
        return None

    match = _FRONTMATTER.match(text)
    if not match:
        logger.warning("skill has no frontmatter: %s", path)
        return None

    fields = _parse_frontmatter(match.group(1))
    body = match.group(2).strip()

    name = str(fields.get("name", "")).strip()
    description = str(fields.get("description", "")).strip()
    if not name or not description:
        logger.warning("skill missing name or description: %s", path)
        return None
    if not body:
        logger.warning("skill has empty body: %s", path)
        return None

    return Skill(
        name=name,
        description=description,
        kinds=list(fields.get("kinds", []) or []),
        keywords=list(fields.get("keywords", []) or []),
        tools=list(fields.get("tools", []) or []),
        body=body,
        path=path,
        builtin=builtin,
        public_targets_only=_flag(fields.get("public_targets_only")),
    )
