"""Overlay operator-managed playbooks from the database onto the file-based skills."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Protocol

from redcell_core.logs import get_logger

from .loader import Skill, SkillError, parse_skill_text
from .registry import builtin_names, load_skills

logger = get_logger("skills.overlay")

SESSION_KINDS = ("general", "network", "osint", "code", "mobile")
MAX_SKILL_BYTES = 1024 * 1024
SKILL_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9 ._()+-]{0,78}[A-Za-z0-9.)+])?$")


class SkillRow(Protocol):
    name: str
    body: str | None
    enabled: bool


class PluginRow(Protocol):
    name: str
    enabled: bool


def skill_slug(name: str) -> str:
    """The slash command form of a playbook name."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def valid_skill_name(name: str) -> bool:
    """True when a name is safe to use as a playbook identifier."""
    return bool(SKILL_NAME.match(name)) and "  " not in name


def normalize_text(text: str) -> str:
    """Use Unix line endings so the frontmatter parser sees the same text on every platform."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def validate_custom_skill(name: str, text: str) -> Skill:
    """Parse a custom playbook for `name`, raising SkillError with a readable reason."""
    if not valid_skill_name(name):
        raise SkillError(
            "name must be 1 to 80 characters of letters, digits, spaces and . _ - + ( ), "
            "starting with a letter or digit"
        )
    if len(text.encode("utf-8")) > MAX_SKILL_BYTES:
        raise SkillError(f"playbook is larger than {MAX_SKILL_BYTES // (1024 * 1024)} MB")
    skill = parse_skill_text(normalize_text(text), default_name=name)
    if skill.name.lower() != name.lower():
        raise SkillError(f"name in the frontmatter ({skill.name!r}) does not match {name!r}")
    unknown = [k for k in skill.kinds if k not in SESSION_KINDS]
    if unknown:
        raise SkillError(
            f"unknown kinds: {', '.join(unknown)} (allowed: {', '.join(SESSION_KINDS)})"
        )
    skill.source = "custom"
    return skill


def resolve_skills(
    rows: Iterable[SkillRow],
    *,
    base: list[Skill] | None = None,
    plugins: Mapping[str, PluginRow] | None = None,
    include_disabled: bool = False,
) -> list[Skill]:
    """Return file-based skills overlaid with database rows, by name, case-insensitively.

    A row with a body adds or replaces a playbook; a row's `enabled` flag hides the
    playbook from runs when false. Disabled skills are kept only with `include_disabled`.
    A row that belongs to a plugin never replaces a file-based playbook, and is off while
    its plugin is off.
    """
    files = load_skills() if base is None else base
    builtins = builtin_names()
    by_key: dict[str, Skill] = {}
    for skill in files:
        key = skill.name.lower()
        by_key[key] = replace(skill, overrides_builtin=skill.source != "builtin" and key in builtins)

    for row in rows:
        key = row.name.lower()
        plugin_id = getattr(row, "plugin_id", None)
        plugin = (plugins or {}).get(plugin_id) if plugin_id else None
        if plugin_id and plugin is None:
            continue
        if plugin and key in by_key:
            continue
        if row.body:
            try:
                skill = parse_skill_text(normalize_text(row.body), default_name=row.name)
            except SkillError as exc:
                logger.warning("custom skill skipped: %s (%s)", row.name, exc)
                continue
            skill.name = row.name
            skill.source = "custom"
            skill.overrides_builtin = key in builtins
            if plugin is not None:
                skill.source = "plugin"
                skill.overrides_builtin = False
                skill.plugin_id = plugin_id
                skill.plugin_name = plugin.name
                skill.plugin_enabled = bool(plugin.enabled)
        else:
            current = by_key.get(key)
            if current is None:
                continue
            skill = replace(current)
        skill.enabled = bool(row.enabled) and skill.plugin_enabled
        skill.customized = True
        by_key[key] = skill

    result = sorted(by_key.values(), key=lambda s: s.name.lower())
    if include_disabled:
        return result
    return [s for s in result if s.enabled]
