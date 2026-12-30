from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import FindingHistory
from . import ids

VALID_ACTIONS = ("created", "edited", "status_changed")


def clean_actor(actor: str) -> str:
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("actor must not be empty")
    return actor.strip()


async def insert(
    s: AsyncSession,
    *,
    finding_id: str,
    session_id: str,
    action: str,
    actor: str,
    changes: dict[str, dict[str, object]],
) -> FindingHistory:
    if action not in VALID_ACTIONS:
        raise ValueError(f"invalid history action: {action}")
    row = FindingHistory(
        id=ids.new_id("fh"),
        finding_id=finding_id,
        session_id=session_id,
        action=action,
        actor=clean_actor(actor),
        changes=dict(changes),
        created_at=ids.now_iso(),
    )
    s.add(row)
    await s.flush()
    return row


async def list_for_finding(s: AsyncSession, finding_id: str) -> list[FindingHistory]:
    stmt = (
        select(FindingHistory)
        .where(FindingHistory.finding_id == finding_id)
        .order_by(FindingHistory.created_at.asc(), FindingHistory.id.asc())
    )
    return list((await s.scalars(stmt)).all())


async def operator_fields(s: AsyncSession, finding_id: str) -> set[str]:
    return {field for row in await list_for_finding(s, finding_id) for field in row.changes}


async def operator_fields_by_finding(s: AsyncSession, session_id: str) -> dict[str, set[str]]:
    stmt = select(FindingHistory.finding_id, FindingHistory.changes).where(FindingHistory.session_id == session_id)
    fields: dict[str, set[str]] = {}
    for finding_id, changes in (await s.execute(stmt)).all():
        fields.setdefault(finding_id, set()).update(changes)
    return fields
