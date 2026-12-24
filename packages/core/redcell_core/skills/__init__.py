"""Composable, user-editable per-technique playbooks (issue #299).

Skills are SKILL.md files with simple frontmatter. The orchestrator can list
them and select the relevant ones to inject into an executor's context by
objective. See docs/SKILLS.md.
"""

from __future__ import annotations

from .loader import Skill, SkillError, parse_skill, parse_skill_text
from .overlay import (
    MAX_SKILL_BYTES,
    SESSION_KINDS,
    normalize_text,
    resolve_skills,
    skill_slug,
    valid_skill_name,
    validate_custom_skill,
)
from .registry import (
    builtin_names,
    clear_cache,
    load_skills,
    render_skills,
    select_skills,
    shortened_skills,
    skill_index,
)
from .sections import read_section

__all__ = [
    "Skill",
    "SkillError",
    "parse_skill",
    "parse_skill_text",
    "normalize_text",
    "resolve_skills",
    "skill_slug",
    "validate_custom_skill",
    "valid_skill_name",
    "builtin_names",
    "MAX_SKILL_BYTES",
    "SESSION_KINDS",
    "load_skills",
    "select_skills",
    "render_skills",
    "shortened_skills",
    "read_section",
    "skill_index",
    "clear_cache",
]
