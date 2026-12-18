"""Load, select and render skill playbooks."""

from __future__ import annotations

import re
from pathlib import Path

from redcell_core.config import settings
from redcell_core.logs import get_logger

from .loader import Skill, parse_skill

logger = get_logger("skills.registry")

_BUILTIN_DIR = Path(__file__).parent / "builtin"
_cache: dict[str, list[Skill]] = {}


def _builtin_dir() -> Path:
    return _BUILTIN_DIR


def _user_files(directory: Path) -> list[Path]:
    paths: list[Path] = []
    for child in sorted(directory.iterdir()):
        if child.is_dir():
            skill_md = child / "SKILL.md"
            if skill_md.is_file():
                paths.append(skill_md)
        elif child.suffix == ".md":
            paths.append(child)
    return paths


def _load_builtin() -> list[Skill]:
    skills: list[Skill] = []
    builtin = _builtin_dir()
    if not builtin.is_dir():
        return skills
    for path in sorted(builtin.glob("*.md")):
        skill = parse_skill(path, builtin=True)
        if skill is not None:
            skills.append(skill)
    return skills


def clear_cache() -> None:
    """Drop the cached per-directory skill lists (for tests)."""
    _cache.clear()


def load_skills(extra_dir: Path | None = None) -> list[Skill]:
    """Load built-in skills plus any user skills, user overriding by name.

    The user directory is `extra_dir` if given, else `settings.skills_dir`.
    """
    user_dir = extra_dir
    if user_dir is None and settings.skills_dir:
        user_dir = Path(settings.skills_dir)

    cache_key = str(user_dir) if user_dir is not None else ""
    if cache_key in _cache:
        return list(_cache[cache_key])

    by_name: dict[str, Skill] = {}
    for skill in _load_builtin():
        by_name[skill.name] = skill

    if user_dir is not None and user_dir.is_dir():
        for path in _user_files(user_dir):
            skill = parse_skill(path, builtin=False)
            if skill is not None:
                by_name[skill.name] = skill

    result = sorted(by_name.values(), key=lambda s: s.name.lower())
    _cache[cache_key] = result
    return list(result)


def _matches(term: str, haystack: str) -> bool:
    if " " in term:
        return term in haystack
    return re.search(rf"\b{re.escape(term)}\b", haystack) is not None


def select_skills(
    objective: str,
    kind: str | None = None,
    *,
    skills: list[Skill] | None = None,
    limit: int = 2,
) -> list[Skill]:
    """Return the top `limit` skills scored by keyword matches in the objective.

    A skill is eligible when its `kinds` is empty or contains `kind`. Score is
    the number of keyword matches in the lowercased objective; a match in the
    skill name counts double. Ties break by name. Deterministic, no model calls.
    """
    if skills is None:
        skills = load_skills()
    text = objective.lower()
    name_kind = (kind or "").lower()

    scored: list[tuple[int, str, Skill]] = []
    for skill in skills:
        if skill.kinds and name_kind not in skill.kinds:
            continue
        score = 0
        skill_name = skill.name.lower()
        for keyword in skill.keywords:
            kw = keyword.lower()
            if _matches(kw, text):
                score += 2 if _matches(kw, skill_name) else 1
        if score > 0:
            scored.append((score, skill.name.lower(), skill))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [skill for _, _, skill in scored[: max(0, limit)]]


def render_skills(skills: list[Skill], max_chars: int = 3500) -> str:
    """Render selected skills as a context block kept under `max_chars`."""
    if not skills:
        return ""
    header = "Relevant skill playbooks (guidance, follow scope and the rules of engagement):"
    parts: list[str] = [header]
    used = len(header)
    for skill in skills:
        block = f"\n\n## {skill.name}\n{skill.description}\n\n{skill.body}"
        remaining = max_chars - used
        if remaining <= 0:
            break
        if len(block) <= remaining:
            parts.append(block)
            used += len(block)
        else:
            parts.append(block[:remaining].rstrip())
            used = max_chars
            break
    return "".join(parts)


def skill_index(skills: list[Skill]) -> list[dict]:
    """Return a listing of skills for a `list_skills` tool or API endpoint."""
    return [
        {
            "name": skill.name,
            "description": skill.description,
            "kinds": list(skill.kinds),
            "keywords": list(skill.keywords),
            "builtin": skill.builtin,
        }
        for skill in skills
    ]
