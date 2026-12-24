from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Plugin, SkillRecord
from ..skills import load_skills, skill_slug
from ..skills.plugins import PluginBundle, PluginSkill, content_hash
from . import ids


@dataclass
class UpdatePlan:
    """What a newer copy of a plugin would change."""

    added: list[PluginSkill] = field(default_factory=list)
    available: list[PluginSkill] = field(default_factory=list)
    changed: list[tuple[SkillRecord, PluginSkill]] = field(default_factory=list)
    removed: list[SkillRecord] = field(default_factory=list)
    kept: list[tuple[str, str]] = field(default_factory=list)


async def list_all(s: AsyncSession) -> list[Plugin]:
    rows = await s.execute(select(Plugin).order_by(func.lower(Plugin.name)))
    return list(rows.scalars().all())


async def get(s: AsyncSession, plugin_id: str, *, lock: bool = False) -> Plugin | None:
    return await s.get(Plugin, plugin_id, with_for_update=lock, populate_existing=lock)


async def get_by_name(s: AsyncSession, name: str) -> Plugin | None:
    rows = await s.execute(select(Plugin).where(func.lower(Plugin.name) == name.lower()))
    return rows.scalars().first()


async def skills_of(s: AsyncSession, plugin_id: str, *, lock: bool = False) -> list[SkillRecord]:
    stmt = select(SkillRecord).where(SkillRecord.plugin_id == plugin_id).order_by(func.lower(SkillRecord.name))
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return list((await s.execute(stmt)).scalars().all())


async def skill_counts(s: AsyncSession) -> dict[str, int]:
    rows = await s.execute(select(SkillRecord.plugin_id, func.count())
                           .where(SkillRecord.plugin_id.is_not(None)).group_by(SkillRecord.plugin_id))
    return {plugin_id: count for plugin_id, count in rows.all()}


def is_edited(row: SkillRecord) -> bool:
    """True when the operator changed the text of an imported skill."""
    return bool(row.source_hash) and content_hash(row.body or "") != row.source_hash


async def collisions(s: AsyncSession, plugin_id: str | None = None) -> dict[str, str]:
    """Names already taken outside `plugin_id`, keyed by slug, with the reason to show."""
    names = {p.id: p.name for p in await list_all(s)}
    taken: dict[str, str] = {}
    for row in (await s.execute(select(SkillRecord))).scalars():
        if row.plugin_id is None:
            taken[skill_slug(row.name)] = "a custom playbook already has this name"
        elif row.plugin_id != plugin_id:
            owner = names.get(row.plugin_id, "another")
            taken[skill_slug(row.name)] = f"the {owner} plugin already has a skill with this name"
    for skill in load_skills():
        taken[skill_slug(skill.name)] = (
            "a built-in playbook already has this name" if skill.source == "builtin"
            else "a playbook in the skills folder already has this name")
    return taken


def _add_skill(s: AsyncSession, plugin: Plugin, skill: PluginSkill, *, enabled: bool) -> None:
    now = ids.now_iso()
    s.add(SkillRecord(id=ids.new_id("skl"), name=skill.name, body=skill.text, enabled=enabled,
                      plugin_id=plugin.id, source_hash=content_hash(skill.text),
                      created_at=now, updated_at=now))


def choose(skills: Iterable[PluginSkill], names: Iterable[str],
           taken: dict[str, str]) -> tuple[list[PluginSkill], list[tuple[str, str]]]:
    """Split the asked-for names into skills that can be stored and ones skipped, with the reason."""
    by_slug: dict[str, PluginSkill] = {}
    for skill in skills:
        if skill.slug not in by_slug or by_slug[skill.slug].reason:
            by_slug[skill.slug] = skill
    chosen: list[PluginSkill] = []
    skipped: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name in names:
        slug = skill_slug(name)
        if slug in seen:
            continue
        seen.add(slug)
        skill = by_slug.get(slug)
        reason = "this skill is not in the plugin" if skill is None else skill.reason or taken.get(slug)
        if skill is None or reason:
            skipped.append((name, reason or ""))
        else:
            chosen.append(skill)
    return chosen, skipped


async def install(s: AsyncSession, bundle: PluginBundle, *, source: str, commit: str,
                  skills: list[PluginSkill]) -> Plugin:
    """Store a plugin and the chosen skills. It starts off, so no run uses them yet."""
    now = ids.now_iso()
    plugin = Plugin(id=ids.new_id("plg"), name=bundle.name, description=bundle.description,
                    version=bundle.version, source=source, entry=bundle.entry, commit=commit,
                    author=bundle.author, license=bundle.license, homepage=bundle.homepage,
                    enabled=False, known_skills=sorted({k.slug for k in bundle.skills}),
                    installed_at=now, updated_at=now)
    s.add(plugin)
    for skill in skills:
        _add_skill(s, plugin, skill, enabled=True)
    await s.flush()
    return plugin


async def set_enabled(s: AsyncSession, plugin: Plugin, enabled: bool) -> Plugin:
    plugin.enabled = enabled
    plugin.updated_at = ids.now_iso()
    await s.flush()
    return plugin


async def delete(s: AsyncSession, plugin: Plugin) -> None:
    await s.execute(sql_delete(SkillRecord).where(SkillRecord.plugin_id == plugin.id))
    await s.delete(plugin)
    await s.flush()


async def plan_update(s: AsyncSession, plugin: Plugin, bundle: PluginBundle, *, lock: bool = False) -> UpdatePlan:
    """Compare a plugin with a newer copy. Lock the skills when the plan will be applied."""
    rows = {skill_slug(row.name): row for row in await skills_of(s, plugin.id, lock=lock)}
    known = set(plugin.known_skills or [])
    upstream: dict[str, PluginSkill] = {}
    for skill in bundle.skills:
        if skill.slug not in upstream or upstream[skill.slug].reason:
            upstream[skill.slug] = skill
    plan = UpdatePlan()
    for slug, skill in upstream.items():
        row = rows.get(slug)
        if row is None:
            (plan.available if slug in known else plan.added).append(skill)
        elif skill.reason:
            plan.kept.append((row.name, f"the new version cannot be used: {skill.reason}"))
        elif content_hash(skill.text) != row.source_hash:
            if is_edited(row):
                plan.kept.append((row.name, "you edited this skill, so your version stays"))
            else:
                plan.changed.append((row, skill))
    for slug, row in rows.items():
        if slug in upstream:
            continue
        if is_edited(row):
            plan.kept.append((row.name, "removed from the plugin, but you edited it, so your version stays"))
        else:
            plan.removed.append(row)
    return plan


async def apply_update(s: AsyncSession, plugin: Plugin, bundle: PluginBundle, plan: UpdatePlan, *,
                       commit: str, skills: list[PluginSkill]) -> Plugin:
    """Apply a plan. Skills new to a plugin that is on start off, so nothing is enabled unasked."""
    now = ids.now_iso()
    for row, skill in plan.changed:
        row.name = skill.name
        row.body = skill.text
        row.source_hash = content_hash(skill.text)
        row.updated_at = now
    for row in plan.removed:
        await s.delete(row)
    for skill in skills:
        _add_skill(s, plugin, skill, enabled=not plugin.enabled)
    plugin.version = bundle.version
    plugin.description = bundle.description
    plugin.author = bundle.author
    plugin.license = bundle.license
    plugin.homepage = bundle.homepage
    plugin.commit = commit
    plugin.known_skills = sorted({k.slug for k in bundle.skills} | set(plugin.known_skills or []))
    plugin.updated_at = now
    await s.flush()
    return plugin
