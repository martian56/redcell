from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from redcell_core import steer
from redcell_core.bus import bus, interception_channel
from redcell_core.repositories import interceptions as interceptions_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.schemas import (
    CreateInterceptionRuleInput,
    DecideInterceptionEventInput,
    InterceptionEvent,
    InterceptionRule,
)
from redcell_core.security import current_user
from redcell_core.signing import signed
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db

router = APIRouter(tags=["interceptions"], dependencies=[Depends(current_user)])


async def _get_session(s: AsyncSession, sid: str):
    row = await sessions_repo.get(s, sid)
    if row is None:
        raise HTTPException(404, "session not found")
    return row


@router.get("/sessions/{sid}/interception-rules", response_model=list[InterceptionRule])
async def list_rules(sid: str, s: AsyncSession = Depends(db)) -> list[InterceptionRule]:
    await _get_session(s, sid)
    rows = await interceptions_repo.list_rules(s, sid)
    return [InterceptionRule.model_validate(r) for r in rows]


@router.post("/sessions/{sid}/interception-rules", response_model=InterceptionRule)
async def create_rule(
    sid: str, body: CreateInterceptionRuleInput, s: AsyncSession = Depends(db)
) -> InterceptionRule:
    await _get_session(s, sid)
    row = await interceptions_repo.create_rule(s, {
        "session_id": sid,
        "pattern": body.pattern,
        "pattern_type": body.pattern_type,
        "tool_filter": body.tool_filter,
        "action": body.action,
    })
    return InterceptionRule.model_validate(row)


@router.delete("/sessions/{sid}/interception-rules/{rule_id}", status_code=204)
async def delete_rule(sid: str, rule_id: str, s: AsyncSession = Depends(db)) -> None:
    await _get_session(s, sid)
    if not await interceptions_repo.delete_rule(s, rule_id):
        raise HTTPException(404, "rule not found")


@router.get("/sessions/{sid}/interception-events", response_model=list[InterceptionEvent])
async def list_events(
    sid: str,
    s: AsyncSession = Depends(db),
    status: str | None = Query(None),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> list[InterceptionEvent]:
    await _get_session(s, sid)
    rows = await interceptions_repo.list_events(s, sid, status=status, limit=limit, offset=offset)
    return [InterceptionEvent.model_validate(e) for e in rows]


@router.post("/sessions/{sid}/interception-events/{event_id}/decide", response_model=InterceptionEvent)
async def decide_event(
    sid: str, event_id: str, body: DecideInterceptionEventInput, s: AsyncSession = Depends(db)
) -> InterceptionEvent:
    await _get_session(s, sid)
    if body.status not in ("approved", "denied"):
        raise HTTPException(422, "status must be 'approved' or 'denied'")
    if body.approve_tool_for_run and body.status != "approved":
        raise HTTPException(422, "approveToolForRun is only valid when approving")
    existing = await interceptions_repo.get_event(s, event_id)
    if existing is None or existing.session_id != sid:
        raise HTTPException(404, "event not found")
    if body.approve_tool_for_run:
        run = await runs_repo.get(s, existing.run_id)
        if run is not None:
            await s.refresh(run, with_for_update=True)
        if run is None or run.status not in runs_repo.LIVE_STATUSES:
            raise HTTPException(409, "This run is no longer active, so its tools cannot be approved.")
    row = await interceptions_repo.lock_event(s, event_id)
    if row is None:
        raise HTTPException(404, "event not found")
    if row.status != "pending":
        raise HTTPException(409, f"This call was already {row.status}.")
    row = await interceptions_repo.decide_event(s, event_id, body.status, body.decided_by)
    extra_rows = []
    if body.approve_tool_for_run:
        await steer.approve_tool_for_run(row.run_id, row.tool_name)
        extra_rows = await interceptions_repo.decide_pending_for_run(
            s,
            row.run_id,
            "approved",
            body.decided_by,
            tool_name=row.tool_name,
            exclude_event_id=row.id,
        )
    schema = InterceptionEvent.model_validate(row)
    await s.commit()
    payload = {"status": body.status, "approveToolForRun": body.approve_tool_for_run}
    channel = interception_channel(event_id)
    await bus.publish_json(channel, signed(channel, payload))
    for extra in extra_rows:
        extra_channel = interception_channel(extra.id)
        await bus.publish_json(extra_channel, signed(extra_channel, payload))
    return schema
