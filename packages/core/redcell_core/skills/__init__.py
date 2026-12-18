"""Composable, user-editable per-technique playbooks (issue #299).

Skills are SKILL.md files with simple frontmatter. The orchestrator can list
them and select the relevant ones to inject into an executor's context by
objective. See docs/SKILLS.md.
"""

from __future__ import annotations

from .loader import Skill, parse_skill
from .registry import (
    clear_cache,
    load_skills,
    render_skills,
    select_skills,
    skill_index,
)

__all__ = [
    "Skill",
    "parse_skill",
    "load_skills",
    "select_skills",
    "render_skills",
    "skill_index",
    "clear_cache",
]
