"""Plugins: preview, install, turn on or off, update and remove bundles of skills."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from redcell_core.models import Plugin
from redcell_core.repositories import plugins as plugins_repo
from redcell_core.schemas import (
    PluginDetail,
    PluginEnabledInput,
    PluginInstallResult,
    PluginOut,
    PluginPreview,
    PluginSkillChange,
    PluginSkillNote,
    PluginSkillPreview,
    PluginSkillRow,
    PluginUpdateInput,
    PluginUpdateResult,
)
from redcell_core.security import current_user
from redcell_core.skills import SkillError, parse_skill_text
from redcell_core.skills.plugins import (
    MAX_ARCHIVE_BYTES,
    PluginBundle,
    PluginError,
    PluginSkill,
    archive_digest,
    clean_text,
    read_plugin,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import plugin_source
from ..deps import db
from ..plugin_source import SourceError

router = APIRouter(tags=["plugins"], dependencies=[Depends(current_user)])

ZIP_PREFIX = "zip:"


def _fields(plugin: Plugin, count: int) -> dict:
    return {
        "id": plugin.id, "name": plugin.name, "description": plugin.description,
        "version": plugin.version, "source": plugin.source, "commit": plugin.commit,
        "author": plugin.author, "license": plugin.license, "homepage": plugin.homepage,
        "enabled": plugin.enabled, "updatable": not plugin.source.startswith(ZIP_PREFIX),
        "skill_count": count, "installed_at": plugin.installed_at, "updated_at": plugin.updated_at,
    }


async def _detail(s: AsyncSession, plugin: Plugin) -> PluginDetail:
    rows = await plugins_repo.skills_of(s, plugin.id)
    skills = []
    for row in rows:
        try:
            description = parse_skill_text(row.body or "", default_name=row.name).description
        except SkillError:
            description = ""
        skills.append(PluginSkillRow(name=row.name, description=description, enabled=row.enabled,
                                     edited=plugins_repo.is_edited(row)))
    return PluginDetail(**_fields(plugin, len(rows)), skills=skills)


async def _require(s: AsyncSession, plugin_id: str, *, lock: bool = False) -> Plugin:
    plugin = await plugins_repo.get(s, plugin_id, lock=lock)
    if plugin is None:
        raise HTTPException(404, "plugin not found")
    return plugin


def _preview_skill(skill: PluginSkill, taken: dict[str, str]) -> PluginSkillPreview:
    clash = None if skill.reason else taken.get(skill.slug)
    return PluginSkillPreview(name=skill.name, path=skill.path, description=skill.description,
                              size=skill.size, valid=skill.reason is None, collides=clash is not None,
                              reason=skill.reason or clash, extra_files=skill.extra_files, body=skill.text)


def _notes(pairs: list[tuple[str, str]]) -> list[PluginSkillNote]:
    return [PluginSkillNote(name=name, reason=reason) for name, reason in pairs]


async def _read(data: bytes, default_name: str) -> PluginBundle:
    try:
        return await asyncio.to_thread(read_plugin, data, default_name)
    except PluginError as exc:
        text = str(exc)
        raise HTTPException(422, f"This plugin cannot be imported: {text}.") from exc


async def _fetch(source_text: str, commit: str | None) -> tuple[PluginBundle, str, str]:
    try:
        source = plugin_source.parse_source(source_text)
        pinned = commit or await plugin_source.resolve_commit(source)
        data = await plugin_source.download(source, pinned)
    except SourceError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return await _read(data, source.repo), str(source), pinned


async def _load(source: str | None, file: UploadFile | None,
                commit: str | None) -> tuple[PluginBundle, str, str]:
    """The plugin, its source label and its commit, from a repository or an uploaded zip."""
    if file is None:
        if not (source or "").strip():
            raise HTTPException(422, "Enter a repository or upload a zip.")
        return await _fetch(source or "", commit)
    if (source or "").strip():
        raise HTTPException(422, "Send either a repository or a zip, not both.")
    data = await file.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise HTTPException(413, f"The zip is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB.")
    digest = archive_digest(data)
    if commit and commit != digest:
        raise HTTPException(409, "This zip is not the one that was previewed. Preview it again.")
    name = clean_text((file.filename or "").replace("\\", "/").rpartition("/")[2], 100) or "plugin.zip"
    return await _read(data, name[:-4] if name.lower().endswith(".zip") else name), f"{ZIP_PREFIX}{name}", digest


def _names(raw: str) -> list[str]:
    try:
        names = json.loads(raw)
    except (ValueError, RecursionError):
        names = None
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise HTTPException(422, "skills must be a JSON list of names")
    if not names:
        raise HTTPException(422, "Choose at least one skill to install.")
    return names


@router.post("/plugins/preview", response_model=PluginPreview)
async def preview_plugin(source: str | None = Form(None), file: UploadFile | None = None,
                         s: AsyncSession = Depends(db)) -> PluginPreview:
    bundle, label, commit = await _load(source, file, None)
    taken = await plugins_repo.collisions(s)
    existing = await plugins_repo.get_by_name(s, bundle.name)
    return PluginPreview(name=bundle.name, description=bundle.description, version=bundle.version,
                         author=bundle.author, license=bundle.license, homepage=bundle.homepage,
                         source=label, commit=commit, installed_id=existing.id if existing else None,
                         skills=[_preview_skill(k, taken) for k in bundle.skills])


@router.post("/plugins/install", response_model=PluginInstallResult)
async def install_plugin(skills: str = Form(...), commit: str = Form(...), source: str | None = Form(None),
                         file: UploadFile | None = None, s: AsyncSession = Depends(db)) -> PluginInstallResult:
    names = _names(skills)
    bundle, label, pinned = await _load(source, file, commit)
    conflict = HTTPException(409, f"A plugin named {bundle.name} is already installed. "
                                  "Update it, or remove it first.")
    if await plugins_repo.get_by_name(s, bundle.name) is not None:
        raise conflict
    chosen, skipped = plugins_repo.choose(bundle.skills, names, await plugins_repo.collisions(s))
    if not chosen:
        reasons = "; ".join(f"{name}: {reason}" for name, reason in skipped[:5])
        raise HTTPException(422, f"None of the chosen skills can be installed. {reasons}.")
    try:
        plugin = await plugins_repo.install(s, bundle, source=label, commit=pinned, skills=chosen)
    except IntegrityError as exc:
        raise HTTPException(409, "A plugin or playbook with the same name was added meanwhile. "
                                 "Preview the plugin again.") from exc
    result = PluginInstallResult(plugin=await _detail(s, plugin), installed=[k.name for k in chosen],
                                 skipped=_notes(skipped))
    await s.commit()
    return result


@router.get("/plugins", response_model=list[PluginOut])
async def list_plugins(s: AsyncSession = Depends(db)) -> list[PluginOut]:
    counts = await plugins_repo.skill_counts(s)
    return [PluginOut(**_fields(p, counts.get(p.id, 0))) for p in await plugins_repo.list_all(s)]


@router.get("/plugins/{plugin_id}", response_model=PluginDetail)
async def get_plugin(plugin_id: str, s: AsyncSession = Depends(db)) -> PluginDetail:
    return await _detail(s, await _require(s, plugin_id))


@router.patch("/plugins/{plugin_id}", response_model=PluginDetail)
async def set_plugin_enabled(plugin_id: str, body: PluginEnabledInput,
                             s: AsyncSession = Depends(db)) -> PluginDetail:
    plugin = await plugins_repo.set_enabled(s, await _require(s, plugin_id), body.enabled)
    detail = await _detail(s, plugin)
    await s.commit()
    return detail


@router.delete("/plugins/{plugin_id}", status_code=204)
async def remove_plugin(plugin_id: str, s: AsyncSession = Depends(db)) -> None:
    await plugins_repo.delete(s, await _require(s, plugin_id, lock=True))
    await s.commit()


@router.post("/plugins/{plugin_id}/update", response_model=PluginUpdateResult)
async def update_plugin(plugin_id: str, body: PluginUpdateInput,
                        s: AsyncSession = Depends(db)) -> PluginUpdateResult:
    plugin = await _require(s, plugin_id)
    if plugin.source.startswith(ZIP_PREFIX):
        raise HTTPException(409, "This plugin came from a zip. Remove it and upload the new zip instead.")
    if body.apply and not body.commit:
        raise HTTPException(422, "Send the commit you reviewed to apply the update.")
    bundle, _, commit = await _fetch(plugin.source, body.commit)
    plugin = await _require(s, plugin_id, lock=True)
    before = plugin.commit
    taken = await plugins_repo.collisions(s, plugin.id)
    plan = await plugins_repo.plan_update(s, plugin, bundle, lock=body.apply)
    result = {
        "applied": body.apply, "current_commit": before, "commit": commit, "version": bundle.version,
        "added": [_preview_skill(k, taken) for k in plan.added],
        "available": [_preview_skill(k, taken) for k in plan.available],
        "changed": [PluginSkillChange(name=k.name, description=k.description, enabled=row.enabled,
                                      body=k.text, current_body=row.body or "") for row, k in plan.changed],
        "removed": [row.name for row in plan.removed],
        "kept": _notes(plan.kept),
    }
    if body.apply:
        names = body.skills if body.skills is not None else [k.name for k in plan.added]
        chosen, skipped = plugins_repo.choose([*plan.added, *plan.available], names, taken)
        try:
            await plugins_repo.apply_update(s, plugin, bundle, plan, commit=commit, skills=chosen)
        except IntegrityError as exc:
            raise HTTPException(409, "A playbook with the same name was added meanwhile. "
                                     "Check for updates again.") from exc
        added = {k.slug for k in chosen}
        result["added"] = [_preview_skill(k, taken) for k in chosen]
        result["available"] = [_preview_skill(k, taken) for k in [*plan.added, *plan.available]
                               if k.slug not in added]
        result["skipped"] = _notes(skipped)
    answer = PluginUpdateResult(**result, plugin=await _detail(s, plugin))
    await s.commit()
    return answer
