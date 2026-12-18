"""Load, select and render skill playbooks."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path

from redcell_core.config import settings
from redcell_core.engine.scope import hosts_in_command, target_host
from redcell_core.logs import get_logger

from .loader import Skill, parse_skill

logger = get_logger("skills.registry")

_BUILTIN_DIR = Path(__file__).parent / "builtin"
_cache: dict[str, list[Skill]] = {}
_builtin_names: set[str] = set()

MIN_SCORE = 2
RUNNER_UP_RATIO = 0.5
BOOST = 0.5
_NON_PUBLIC_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".home.arpa", ".localdomain")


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
    _builtin_names.clear()


def builtin_names() -> set[str]:
    """Lowercased names of the playbooks that ship with REDCELL."""
    if not _builtin_names:
        _builtin_names.update(skill.name.lower() for skill in _load_builtin())
    return set(_builtin_names)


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


def _is_public_host(host: str) -> bool:
    host = host.strip("[]").lower().rstrip(".")
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    if host == "localhost" or "." not in host:
        return False
    return not host.endswith(_NON_PUBLIC_SUFFIXES)


def _target_hosts(objective: str, targets: list[str] | None) -> list[str]:
    hosts = hosts_in_command(objective)
    if hosts:
        return hosts
    out: list[str] = []
    for target in targets or []:
        host = target_host(str(target))
        if host:
            out.append(host)
    return out


def _targets_non_public(objective: str, targets: list[str] | None) -> bool:
    hosts = _target_hosts(objective, targets)
    return bool(hosts) and not any(_is_public_host(h) for h in hosts)


def _score(skill: Skill, text: str) -> int:
    score = 0
    skill_name = skill.name.lower()
    for keyword in skill.keywords:
        kw = keyword.lower()
        if _matches(kw, text):
            score += 2 if _matches(kw, skill_name) else 1
    return score


def _boosted(skill: Skill, boosted: set[str]) -> bool:
    return skill.name.lower() in boosted or any(kw.lower() in boosted for kw in skill.keywords)


def select_skills(
    objective: str,
    kind: str | None = None,
    *,
    skills: list[Skill] | None = None,
    limit: int = 2,
    targets: list[str] | None = None,
    boost: tuple[str, ...] | list[str] = (),
) -> list[Skill]:
    """Return up to `limit` skills whose keyword matches in the objective are strong enough.

    A skill is eligible when its `kinds` is empty or contains `kind`. Score is
    the number of keyword matches in the lowercased objective; a match in the
    skill name counts double. The kind alone never scores. The best skill needs
    at least `MIN_SCORE`; each further skill needs `MIN_SCORE` and at least
    `RUNNER_UP_RATIO` of the best score. Skills marked `public_targets_only` are
    skipped when every host named in the objective (or else in `targets`) is
    loopback, private or an internal name. A skill named in `boost` (by name or
    keyword) that already qualifies gets `BOOST` added for ranking, so a kind's
    default playbooks win ties and close calls but never qualify on the kind
    alone. Ties break by name. Deterministic.
    """
    if skills is None:
        skills = load_skills()
    if limit <= 0:
        return []
    text = objective.lower()
    name_kind = (kind or "").lower()
    non_public: bool | None = None
    boosted = {b.strip().lower() for b in boost if b.strip()}

    scored: list[tuple[float, str, int, Skill]] = []
    for skill in skills:
        if skill.kinds and name_kind not in skill.kinds:
            continue
        score = _score(skill, text)
        if score < MIN_SCORE:
            continue
        if skill.public_targets_only:
            if non_public is None:
                non_public = _targets_non_public(objective, targets)
            if non_public:
                continue
        bonus = BOOST if boosted and _boosted(skill, boosted) else 0
        scored.append((score + bonus, skill.name.lower(), score, skill))

    if not scored:
        return []
    scored.sort(key=lambda item: (-item[0], item[1]))
    floor = max(MIN_SCORE, max(item[2] for item in scored) * RUNNER_UP_RATIO)
    picked = [scored[0][3]]
    for score, _, _, skill in scored[1:]:
        if len(picked) >= limit:
            break
        if score >= floor:
            picked.append(skill)
    return picked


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
