from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Plugin, SkillRecord
from ..skills import Skill, resolve_skills
from . import ids


async def list_rows(s: AsyncSession) -> list[SkillRecord]:
    rows = await s.execute(select(SkillRecord).order_by(SkillRecord.name))
    return list(rows.scalars().all())


async def get_row(s: AsyncSession, name: str) -> SkillRecord | None:
    rows = await s.execute(select(SkillRecord).where(func.lower(SkillRecord.name) == name.lower()))
    return rows.scalars().first()


async def save_body(s: AsyncSession, name: str, body: str) -> SkillRecord:
    """Create or replace the custom playbook stored under `name`."""
    now = ids.now_iso()
    row = await get_row(s, name)
    if row is None:
        row = SkillRecord(id=ids.new_id("skl"), name=name, body=body, enabled=True,
                          created_at=now, updated_at=now)
        s.add(row)
    else:
        row.name = name
        row.body = body
        row.updated_at = now
    await s.flush()
    return row


async def set_enabled(s: AsyncSession, name: str, enabled: bool) -> SkillRecord | None:
    """Turn a playbook on or off; a body-less row that is turned back on is removed."""
    now = ids.now_iso()
    row = await get_row(s, name)
    if row is None:
        if enabled:
            return None
        row = SkillRecord(id=ids.new_id("skl"), name=name, body=None, enabled=False,
                          created_at=now, updated_at=now)
        s.add(row)
    elif enabled and not row.body:
        await s.delete(row)
        await s.flush()
        return None
    else:
        row.enabled = enabled
        row.updated_at = now
    await s.flush()
    return row


async def delete_row(s: AsyncSession, name: str) -> bool:
    result = await s.execute(delete(SkillRecord).where(func.lower(SkillRecord.name) == name.lower()))
    await s.flush()
    return bool(result.rowcount)


async def effective(s: AsyncSession, *, include_disabled: bool = False) -> list[Skill]:
    """File-based playbooks overlaid with the stored rows, read fresh from the database."""
    plugins = {p.id: p for p in (await s.execute(select(Plugin))).scalars()}
    return resolve_skills(await list_rows(s), plugins=plugins, include_disabled=include_disabled)


async def find(s: AsyncSession, name: str) -> Skill | None:
    key = name.lower()
    for skill in await effective(s, include_disabled=True):
        if skill.name.lower() == key:
            return skill
    return None
