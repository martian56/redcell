"""Playbook (skill) management: list, view, save, enable or disable, and reset."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from redcell_core.repositories import plugins as plugins_repo
from redcell_core.repositories import skills as skills_repo
from redcell_core.schemas import SkillDetail, SkillEnabledInput, SkillSaveInput, SkillSummary
from redcell_core.security import current_user
from redcell_core.skills import Skill, SkillError, skill_slug, validate_custom_skill
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db

router = APIRouter(tags=["skills"], dependencies=[Depends(current_user)])


def _summary_fields(skill: Skill) -> dict:
    return {
        "name": skill.name,
        "description": skill.description,
        "kinds": list(skill.kinds),
        "keywords": list(skill.keywords),
        "source": skill.source,
        "enabled": skill.enabled,
        "overrides_builtin": skill.overrides_builtin,
        "customized": skill.customized,
        "plugin_id": skill.plugin_id,
        "plugin_name": skill.plugin_name,
        "plugin_enabled": skill.plugin_enabled,
    }


def _detail(skill: Skill) -> SkillDetail:
    return SkillDetail(
        **_summary_fields(skill),
        tools=list(skill.tools),
        public_targets_only=skill.public_targets_only,
        body=skill.text,
    )


async def _refuse_shadowed(s: AsyncSession, name: str) -> None:
    row = await skills_repo.get_row(s, name)
    skill = await skills_repo.find(s, name)
    if row is None or not row.plugin_id or skill is None or skill.plugin_id:
        return
    plugin = await plugins_repo.get(s, row.plugin_id)
    owner = plugin.name if plugin else "another"
    raise HTTPException(409, f"The {owner} plugin has a playbook with the same name. "
                             "Remove the plugin to change this one.")


async def _refuse_taken_command(s: AsyncSession, name: str) -> None:
    """Refuse a new playbook whose slash command another one already has: the chat menu shows only one."""
    slug = skill_slug(name)
    await s.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"skills:{slug}"))))
    skills = await skills_repo.effective(s, include_disabled=True)
    if any(k.name.lower() == name.lower() for k in skills):
        return
    owner = next((k for k in skills if skill_slug(k.name) == slug), None)
    if owner is not None:
        raise HTTPException(409, f"The playbook {owner.name} already uses the command /{slug}. Choose another name.")


async def _require(s: AsyncSession, name: str) -> Skill:
    skill = await skills_repo.find(s, name)
    if skill is None:
        raise HTTPException(404, "skill not found")
    return skill


@router.get("/skills", response_model=list[SkillSummary])
async def list_skills(s: AsyncSession = Depends(db)) -> list[SkillSummary]:
    return [SkillSummary(**_summary_fields(k)) for k in await skills_repo.effective(s, include_disabled=True)]


@router.get("/skills/{name}", response_model=SkillDetail)
async def get_skill(name: str, s: AsyncSession = Depends(db)) -> SkillDetail:
    return _detail(await _require(s, name))


@router.put("/skills/{name}", response_model=SkillDetail)
async def save_skill(name: str, body: SkillSaveInput, s: AsyncSession = Depends(db)) -> SkillDetail:
    try:
        parsed = validate_custom_skill(name, body.body)
    except SkillError as exc:
        raise HTTPException(422, str(exc)) from exc
    await _refuse_shadowed(s, parsed.name)
    await _refuse_taken_command(s, parsed.name)
    await skills_repo.save_body(s, parsed.name, parsed.text)
    return _detail(await _require(s, parsed.name))


@router.patch("/skills/{name}", response_model=SkillDetail)
async def set_skill_enabled(name: str, body: SkillEnabledInput, s: AsyncSession = Depends(db)) -> SkillDetail:
    skill = await _require(s, name)
    if body.enabled and not skill.plugin_enabled:
        raise HTTPException(409, f"Turn on the {skill.plugin_name} plugin to use this playbook.")
    await _refuse_shadowed(s, skill.name)
    await skills_repo.set_enabled(s, skill.name, body.enabled)
    return _detail(await _require(s, skill.name))


@router.delete("/skills/{name}", status_code=204)
async def reset_skill(name: str, s: AsyncSession = Depends(db)) -> None:
    if not await skills_repo.delete_row(s, name):
        raise HTTPException(404, "skill has no custom playbook or override to remove")
