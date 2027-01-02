from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.interception import InterceptionEvent, InterceptionRule
from . import ids


async def list_rules(s: AsyncSession, session_id: str) -> list[InterceptionRule]:
    stmt = select(InterceptionRule).where(
        InterceptionRule.session_id == session_id
    ).order_by(InterceptionRule.created_at.desc())
    return list((await s.scalars(stmt)).all())


async def create_rule(s: AsyncSession, data: dict) -> InterceptionRule:
    row = InterceptionRule(
        id=data.get("id") or ids.new_id("ir"),
        created_at=data.get("created_at") or ids.now_iso(),
        **{k: v for k, v in data.items() if k not in ("id", "created_at")},
    )
    s.add(row)
    await s.flush()
    return row


async def delete_rule(s: AsyncSession, session_id: str, rule_id: str) -> bool:
    row = await s.get(InterceptionRule, rule_id)
    if row is None or row.session_id != session_id:
        return False
    await s.delete(row)
    await s.flush()
    return True


async def create_event(s: AsyncSession, data: dict) -> InterceptionEvent:
    row = InterceptionEvent(
        id=data.get("id") or ids.new_id("ie"),
        created_at=data.get("created_at") or ids.now_iso(),
        **{k: v for k, v in data.items() if k not in ("id", "created_at")},
    )
    s.add(row)
    await s.flush()
    return row


async def list_events(
    s: AsyncSession,
    session_id: str,
    *,
    status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[InterceptionEvent]:
    stmt = select(InterceptionEvent).where(InterceptionEvent.session_id == session_id)
    if status:
        stmt = stmt.where(InterceptionEvent.status == status)
    stmt = stmt.order_by(InterceptionEvent.created_at.desc())
    if offset:
        stmt = stmt.offset(offset)
    if limit:
        stmt = stmt.limit(limit)
    return list((await s.scalars(stmt)).all())


async def get_event(s: AsyncSession, event_id: str) -> InterceptionEvent | None:
    return await s.get(InterceptionEvent, event_id)


async def lock_event(s: AsyncSession, event_id: str) -> InterceptionEvent | None:
    return await s.get(InterceptionEvent, event_id, with_for_update=True, populate_existing=True)


async def decide_event(
    s: AsyncSession, event_id: str, status: str, decided_by: str, *, only_pending: bool = False
) -> InterceptionEvent | None:
    row = await lock_event(s, event_id)
    if not row:
        return None
    if only_pending and row.status != "pending":
        return row
    row.status = status
    row.decided_by = decided_by
    row.decided_at = ids.now_iso()
    await s.flush()
    return row


async def pending_by_runs(
    s: AsyncSession, run_ids: list[str]
) -> dict[str, tuple[InterceptionEvent, int]]:
    if not run_ids:
        return {}
    stmt = (
        select(InterceptionEvent)
        .where(
            InterceptionEvent.run_id.in_(run_ids),
            InterceptionEvent.status == "pending",
        )
        .order_by(InterceptionEvent.created_at.asc(), InterceptionEvent.id.asc())
    )
    rows = list((await s.scalars(stmt)).all())
    grouped: dict[str, tuple[InterceptionEvent, int]] = {}
    for row in rows:
        if row.run_id not in grouped:
            grouped[row.run_id] = (row, 1)
        else:
            first, count = grouped[row.run_id]
            grouped[row.run_id] = (first, count + 1)
    return grouped


async def decide_pending_for_run(
    s: AsyncSession,
    run_id: str,
    status: str,
    decided_by: str,
    *,
    tool_name: str | None = None,
    exclude_event_id: str | None = None,
) -> list[InterceptionEvent]:
    stmt = select(InterceptionEvent).where(
        InterceptionEvent.run_id == run_id,
        InterceptionEvent.status == "pending",
    )
    if tool_name is not None:
        stmt = stmt.where(InterceptionEvent.tool_name == tool_name)
    if exclude_event_id is not None:
        stmt = stmt.where(InterceptionEvent.id != exclude_event_id)
    stmt = stmt.order_by(InterceptionEvent.id).with_for_update().execution_options(populate_existing=True)
    rows = list((await s.scalars(stmt)).all())
    if not rows:
        return []
    now = ids.now_iso()
    for row in rows:
        row.status = status
        row.decided_by = decided_by
        row.decided_at = now
    await s.flush()
    return rows
