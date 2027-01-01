from __future__ import annotations

import datetime as dt

from sqlalchemy import case, cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Event, Run, Session
from ..run_names import default_run_name
from . import ids

PHASES = ["Reconnaissance", "Exploitation", "Post-Exploitation", "Reporting"]
_PHASE_RANK = {p: i for i, p in enumerate(PHASES)}
LIVE_STATUSES = ("queued", "running", "paused")
PLANNING = "planning"
FAILURE_REASON_LIMIT = 400


def over_budget(tokens: int | None, budget_tokens: int | None) -> bool:
    return bool(budget_tokens) and (tokens or 0) >= budget_tokens


async def list_for_session(s: AsyncSession, sid: str, *, status: str | None = None,
                           q: str | None = None, limit: int | None = None, offset: int = 0) -> list[Run]:
    from ._query import paginate, search
    stmt = select(Run).where(Run.session_id == sid)
    if status:
        stmt = stmt.where(Run.status == status)
    stmt = search(stmt, q, [Run.name, Run.model])
    stmt = paginate(stmt.order_by(Run.started_at.desc(), Run.id.desc()), limit, offset)
    return list((await s.scalars(stmt)).all())


async def recent(s: AsyncSession, limit: int) -> list[tuple[Run, str, str]]:
    last_event = (select(func.max(Event.ts)).where(Event.run_id == Run.id)
                  .correlate(Run).scalar_subquery())
    activity = func.coalesce(last_event, Run.started_at).label("last_activity_at")
    live_first = case((Run.status.in_(LIVE_STATUSES), 0), else_=1)
    stmt = (select(Run, Session.name, activity)
            .join(Session, Session.id == Run.session_id)
            .where(Run.kind != PLANNING)
            .order_by(live_first, activity.desc(), Run.id.desc())
            .limit(limit))
    return [(r, name, at) for r, name, at in (await s.execute(stmt)).all()]


async def live_for_session(s: AsyncSession, sid: str) -> list[Run]:
    stmt = select(Run).where(Run.session_id == sid, Run.status.in_(LIVE_STATUSES))
    return list((await s.scalars(stmt)).all())


async def live_ids_for_sessions(s: AsyncSession, sids: list[str]) -> dict[str, list[str]]:
    if not sids:
        return {}
    stmt = (
        select(Run.session_id, Run.id)
        .where(Run.session_id.in_(sids), Run.status.in_(LIVE_STATUSES))
        .order_by(Run.session_id, Run.started_at.desc(), Run.id.desc())
    )
    grouped: dict[str, list[str]] = {sid: [] for sid in sids}
    for sid, rid in (await s.execute(stmt)).all():
        grouped.setdefault(sid, []).append(rid)
    return grouped


async def latest_status(s: AsyncSession, sid: str) -> str | None:
    """The status of the session's live run, or of its newest run when none is live."""
    rank = case((Run.status == "running", 0), (Run.status == "queued", 1), (Run.status == "paused", 2), else_=3)
    return await s.scalar(select(Run.status).where(Run.session_id == sid, Run.kind != PLANNING)
                          .order_by(rank, Run.started_at.desc(), Run.id.desc()).limit(1))


async def latest_statuses(s: AsyncSession, sids: list[str]) -> dict[str, str]:
    """The status of each session's live run, or of its newest run when none is live."""
    if not sids:
        return {}
    rank = case((Run.status == "running", 0), (Run.status == "queued", 1), (Run.status == "paused", 2), else_=3)
    rn = func.row_number().over(
        partition_by=Run.session_id,
        order_by=(rank, Run.started_at.desc(), Run.id.desc()),
    ).label("rn")
    ranked = (
        select(Run.session_id, Run.status, rn)
        .where(Run.session_id.in_(sids), Run.kind != PLANNING)
        .subquery()
    )
    stmt = select(ranked.c.session_id, ranked.c.status).where(ranked.c.rn == 1)
    return {sid: status for sid, status in (await s.execute(stmt)).all()}


async def get(s: AsyncSession, rid: str) -> Run | None:
    return await s.get(Run, rid)


async def _locked(s: AsyncSession, rid: str) -> Run | None:
    stmt = select(Run).where(Run.id == rid).with_for_update().execution_options(populate_existing=True)
    return await s.scalar(stmt)


def _move_to(row: Run, status: str) -> None:
    """Change the status and keep the active time: only time spent running counts."""
    now = dt.datetime.now(dt.UTC)
    if status == "running":
        row.active_since = row.active_since or now.isoformat()
    elif row.active_since:
        active = int((now - dt.datetime.fromisoformat(row.active_since)).total_seconds())
        row.elapsed_sec = (row.elapsed_sec or 0) + max(0, active)
        row.active_since = None
    row.status = status


async def create(s: AsyncSession, data: dict) -> Run:
    row = Run(id=data.get("id") or ids.new_id("run"),
              started_at=data.get("started_at") or ids.now_iso(),
              **{k: v for k, v in data.items() if k not in ("id", "started_at")})
    if row.status == "running":
        _move_to(row, "running")
    s.add(row)
    await s.flush()
    return row


async def start_if_not_running(s: AsyncSession, rid: str) -> bool:
    row = await _locked(s, rid)
    if row is None or row.status == "running":
        return False
    _move_to(row, "running")
    await s.flush()
    return True


async def change_status(s: AsyncSession, rid: str, status: str, *, allowed: tuple[str, ...]) -> bool:
    row = await _locked(s, rid)
    if row is None or row.status not in allowed:
        return False
    _move_to(row, status)
    await s.flush()
    return True


async def claim(s: AsyncSession, rid: str) -> bool:
    row = await _locked(s, rid)
    if row is None or row.kind == PLANNING or row.status not in ("queued", "running"):
        return False
    _move_to(row, "running")
    await s.flush()
    return True


async def set_status(s: AsyncSession, rid: str, status: str) -> Run | None:
    row = await _locked(s, rid)
    if row:
        _move_to(row, status)
        await s.flush()
    return row


async def pause_timer(s: AsyncSession, rid: str) -> None:
    row = await _locked(s, rid)
    if row is None or not row.active_since:
        return
    now = dt.datetime.now(dt.UTC)
    active = int((now - dt.datetime.fromisoformat(row.active_since)).total_seconds())
    row.elapsed_sec = (row.elapsed_sec or 0) + max(0, active)
    row.active_since = None
    await s.flush()


async def resume_timer(s: AsyncSession, rid: str) -> None:
    row = await _locked(s, rid)
    if row is None or row.status != "running" or row.active_since:
        return
    row.active_since = dt.datetime.now(dt.UTC).isoformat()
    await s.flush()


async def set_failed(s: AsyncSession, rid: str, reason: str | None) -> Run | None:
    row = await _locked(s, rid)
    if row:
        _move_to(row, "failed")
        row.failure_reason = (reason or "").strip()[:FAILURE_REASON_LIMIT] or None
        await s.flush()
    return row


async def set_cut_short(s: AsyncSession, rid: str, reason: str) -> Run | None:
    row = await _locked(s, rid)
    if row:
        _move_to(row, "stopped")
        row.failure_reason = reason[:FAILURE_REASON_LIMIT]
        await s.flush()
    return row


async def set_phase(s: AsyncSession, rid: str, phase: str) -> str | None:
    """Advance the run's phase along the engagement pipeline, forward only:
    Reconnaissance -> Exploitation -> Post-Exploitation -> Reporting. Unknown phases
    and backward moves are ignored. Returns the effective phase, or None if missing.

    The advance is one conditional UPDATE that matches only lower-ranked stored
    phases, so concurrent milestones cannot race the phase backward."""
    target = _PHASE_RANK.get(phase)
    if target is not None:
        lower = [p for p, r in _PHASE_RANK.items() if r < target]
        await s.execute(update(Run).where(Run.id == rid, Run.phase.in_(lower)).values(phase=phase))
        await s.flush()
    row = await s.get(Run, rid)
    if row is None:
        return None
    await s.refresh(row)
    return row.phase


async def to_charge(s: AsyncSession, sid: str, rid: str | None = None) -> str | None:
    """The run a call made outside any run is booked on: `rid` while it exists, else the session's latest
    engagement run. Planning runs are left out because their cost counts toward the planning cap."""
    stmt = (select(Run.id).where(Run.session_id == sid, Run.kind != PLANNING)
            .order_by(case((Run.id == rid, 0), else_=1), Run.started_at.desc(), Run.id.desc()).limit(1))
    return await s.scalar(stmt)


async def set_meters(s: AsyncSession, rid: str, tokens_delta: int, cost_delta: float, elapsed_delta: int,
                     *, input_delta: int = 0, output_delta: int = 0) -> int:
    stmt = (
        update(Run)
        .where(Run.id == rid)
        .values(
            tokens=func.coalesce(Run.tokens, 0) + tokens_delta,
            input_tokens=func.coalesce(Run.input_tokens, 0) + input_delta,
            output_tokens=func.coalesce(Run.output_tokens, 0) + output_delta,
            cost_usd=func.coalesce(Run.cost_usd, 0.0) + cost_delta,
            elapsed_sec=func.coalesce(Run.elapsed_sec, 0) + elapsed_delta,
        )
        .returning(Run.tokens)
    )
    row = (await s.execute(stmt)).first()
    await s.flush()
    return int(row[0]) if row and row[0] is not None else 0


async def set_plan(s: AsyncSession, rid: str, tasks: list[dict]) -> Run | None:
    row = await s.get(Run, rid)
    if row:
        row.plan = [dict(t) for t in tasks]
        await s.flush()
    return row


async def previous_in_session(s: AsyncSession, rid: str) -> Run | None:
    current = await s.get(Run, rid)
    if current is None:
        return None
    stmt = (select(Run)
            .where(Run.session_id == current.session_id, Run.id != rid,
                   Run.started_at <= current.started_at)
            .order_by(Run.started_at.desc(), Run.id.desc())
            .limit(1))
    return (await s.scalars(stmt)).first()


async def latest_with_model(s: AsyncSession, sid: str) -> Run | None:
    stmt = (select(Run).where(Run.session_id == sid, Run.model != "")
            .order_by(Run.started_at.desc(), Run.id.desc()).limit(1))
    return (await s.scalars(stmt)).first()


async def planning_for_session(s: AsyncSession, sid: str) -> Run | None:
    stmt = (select(Run).where(Run.session_id == sid, Run.kind == PLANNING)
            .order_by(Run.started_at.desc(), Run.id.desc()).limit(1))
    return (await s.scalars(stmt)).first()


async def engagement_count(s: AsyncSession, sid: str) -> int:
    stmt = select(func.count()).select_from(Run).where(Run.session_id == sid, Run.kind != PLANNING)
    return int(await s.scalar(stmt) or 0)


async def has_engagement_run(s: AsyncSession, sid: str) -> bool:
    return await engagement_count(s, sid) > 0


async def default_name(s: AsyncSession, sid: str, instruction: str | None, brief: str | None) -> str:
    earlier = await engagement_count(s, sid)
    if not earlier and not (instruction or "").strip():
        instruction = brief
    return default_run_name(instruction, earlier + 1)


async def merge_planner(s: AsyncSession, rid: str, patch: dict) -> None:
    current = func.coalesce(Run.planner, cast({}, JSONB))
    await s.execute(update(Run).where(Run.id == rid).values(planner=current.op("||")(cast(patch, JSONB))))
    await s.flush()


async def drop_planner_key(s: AsyncSession, rid: str, key: str) -> bool:
    result = await s.execute(
        update(Run).where(Run.id == rid, Run.planner.has_key(key)).values(planner=Run.planner.op("-")(key)))
    await s.flush()
    return (result.rowcount or 0) > 0


async def list_by_status(s: AsyncSession, status: str) -> list[Run]:
    return list((await s.scalars(select(Run).where(Run.status == status))).all())
