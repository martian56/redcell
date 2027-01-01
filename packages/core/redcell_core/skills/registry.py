"""Load, select and render skill playbooks."""

from __future__ import annotations

import ipaddress
import re
from itertools import pairwise
from pathlib import Path

from redcell_core.config import settings
from redcell_core.engine.scope import hosts_in_command, target_host
from redcell_core.logs import get_logger

from .loader import Skill, parse_skill
from .sections import shorten

logger = get_logger("skills.registry")

_BUILTIN_DIR = Path(__file__).parent / "builtin"
_cache: dict[str, list[Skill]] = {}
_builtin_names: set[str] = set()

MIN_SCORE = 2
RUNNER_UP_RATIO = 0.5
BOOST = 0.5
_WORD = re.compile(r"[a-z0-9][a-z0-9+#]*")
_GENERIC_WORDS = frozenset("""
a an and any all are as at be been but by can do does each every for from has have how if in into is it
its may more must new no not of on one or other should so such than that the their then these this to use used
user users using via was were when where whether which while will with within without you your
agent analysis application applications apps app assessment attack attacks attacking audit auditing based
check checking checks common comprehensive covers cover code data detect detecting detection expert find
finding findings guide guidance help helps including identify issue issues methodology offensive
pentest pentesting pentester penetration perform playbook practice practices review reviewing run running
scan scanning scope security skill skills step steps system systems target targets task tasks technique
techniques test testing tests tool tools vulnerabilities vulnerability web website
""".split())
_DESCRIPTION_CHARS = 2000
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
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", haystack) is not None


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


def _name_terms(skill: Skill) -> list[str]:
    words = _WORD.findall(skill.name.lower())
    return list(dict.fromkeys(w for w in words if len(w) > 1 and w not in _GENERIC_WORDS))


def _description_phrases(skill: Skill) -> set[str]:
    phrases: set[str] = set()
    for part in re.split(r"[^a-z0-9+# -]", skill.description[:_DESCRIPTION_CHARS].lower()):
        words = part.replace("-", " ").split()
        phrases.update(f"{a} {b}" for a, b in pairwise(words)
                       if a not in _GENERIC_WORDS and b not in _GENERIC_WORDS)
    return phrases


def _score_without_keywords(skill: Skill, text: str) -> int:
    """Score an imported skill that names no keywords by its name and description.

    Each distinctive word of the name counts 1, or 2 when it is the only one. Two distinctive
    words that stand next to each other in both the description and the objective add 2, once.
    """
    words = " ".join(_WORD.findall(text))
    terms = _name_terms(skill)
    score = sum(2 if len(terms) == 1 else 1 for term in terms if _matches(term, words))
    padded = f" {words} "
    if any(f" {phrase} " in padded for phrase in _description_phrases(skill)):
        score += 2
    return score


def _score(skill: Skill, text: str) -> int:
    if skill.plugin_id and not skill.keywords:
        return _score_without_keywords(skill, text)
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
    skill name counts double. A plugin skill that names no keywords is scored by its
    name and description instead. The kind alone never scores. The best skill needs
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


_HEADER = "Relevant skill playbooks (guidance, follow scope and the rules of engagement):"
RENDER_CHARS = 8000


def _share(skills: list[Skill], max_chars: int) -> int:
    return max(0, max_chars - len(_HEADER)) // len(skills)


def _block(skill: Skill) -> str:
    return f"\n\n## {skill.name}\n{skill.description}\n\n{skill.body}"


def shortened_skills(skills: list[Skill], max_chars: int = RENDER_CHARS) -> list[Skill]:
    """The skills that `render_skills` cannot show in full."""
    return [skill for skill in skills if len(_block(skill)) > _share(skills, max_chars)]


def render_skills(skills: list[Skill], max_chars: int = RENDER_CHARS) -> str:
    """Render selected skills as a context block, giving each an equal share of `max_chars`.

    A skill longer than its share is shown as its opening part and a list of its sections.
    """
    if not skills:
        return ""
    share = _share(skills, max_chars)
    parts: list[str] = [_HEADER]
    for skill in skills:
        block = _block(skill)
        parts.append(block if len(block) <= share else shorten(block, len(block) - len(skill.body), skill, share))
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
