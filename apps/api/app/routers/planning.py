"""Sessions start as a planning chat: a draft session, the planner's conversation, and the start gate.

A run starts only from an operator request: the start route, or an operator chat message that
confirms a start card the planner showed. Nothing the planner reads or says can start one."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from redcell_core import queue, steer
from redcell_core.bus import bus
from redcell_core.chat_feed import publish_message
from redcell_core.db import session_scope
from redcell_core.engine.planning import settings as draft
from redcell_core.engine.planning.heuristics import provisional_name
from redcell_core.engine.planning.prompt import is_confirmation
from redcell_core.logs import get_logger
from redcell_core.models import Run as RunRow
from redcell_core.models import Session as SessionRow
from redcell_core.repositories import agents as agents_repo
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import chat_queue
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.schemas import (
    ChatMessage,
    ChatSendInput,
    CreateDraftSessionInput,
    LlmSettings,
    Run,
    Session,
    StartSessionOutput,
)
from redcell_core.security import current_user
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db
from ..ratelimit import rate_limit
from .resources import _get_session, _session_schema, chat_attachments

router = APIRouter(tags=["planning"], dependencies=[Depends(current_user)])

PLANNING = "planning"


async def _default_model(s: AsyncSession) -> tuple[str, str]:
    cfg = await settings_repo.get(s)
    base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
    return base.provider, base.model


async def _publish(row) -> None:
    await publish_message(bus, row)


@router.post("/sessions/draft", response_model=Session,
             dependencies=[Depends(rate_limit("draft-session", 20, 60))])
async def create_draft(body: CreateDraftSessionInput, s: AsyncSession = Depends(db)) -> Session:
    text = body.text.strip()
    provider, model = await _default_model(s)
    row = await sessions_repo.create(s, {
        "name": provisional_name(text) if text else "New session", "client": "", "kind": "general",
        "scope": [], "targets": [], "exclusions": [], "status": PLANNING, "noise_profile": "balanced",
        "interception_mode": "autonomous",
    })
    run = await runs_repo.create(s, {
        "session_id": row.id, "name": "Planning", "kind": runs_repo.PLANNING, "status": PLANNING,
        "phase": "Planning", "provider": provider, "model": model,
        "planner": {"snapshot": await draft.snapshot(s, row)},
    })
    await sessions_repo.set_active_run(s, row.id, run.id)
    msg = None
    if text or body.attachments:
        attachments = await chat_attachments(s, row.id, body.attachments)
        msg = await chat_repo.create(s, run.id, "operator", text, attachments=attachments)
    schema = await _session_schema(s, row)
    await s.commit()
    if msg is not None:
        await _publish(msg)
        await queue.enqueue("plan_turn", run.id)
    return schema


async def _post_line(run_id: str, text: str) -> None:
    async with session_scope() as s:
        row = await chat_repo.create(s, run_id, "assistant", text)
    await _publish(row)


async def begin_run(s: AsyncSession, sid: str):
    """Leave planning and create the first run. Locks the session row so two start requests
    cannot both pass the planning check."""
    await s.execute(select(SessionRow.id).where(SessionRow.id == sid).with_for_update())
    session = await _get_session(s, sid)
    await s.refresh(session)
    if session.status != PLANNING:
        raise HTTPException(409, "This session has already started.")
    catalog = await draft.load_catalog(s)
    snap = await draft.snapshot(s, session)
    problems = draft.start_problems(snap, catalog, has_app_file=await draft.has_app_file(s, sid))
    if problems:
        raise HTTPException(422, " ".join(problems))
    if await runs_repo.live_for_session(s, sid):
        raise HTTPException(409, "this session already has a run in progress; stop it or wait for it to finish")
    planning = await runs_repo.planning_for_session(s, sid)
    if planning is not None:
        planning.status = "completed"
        await runs_repo.drop_planner_key(s, planning.id, "confirm")
    provider, model = await _default_model(s)
    if session.model:
        provider, model = session.provider or provider, session.model
    run = await runs_repo.create(s, {"session_id": sid, "name": await runs_repo.default_name(s, sid, None, session.brief),
                                     "status": "queued", "phase": "Reconnaissance", "model": model,
                                     "provider": provider})
    await sessions_repo.update(s, sid, {"status": "active"})
    await sessions_repo.set_active_run(s, sid, run.id)
    await agents_repo.add(s, {"run_id": run.id, "name": "orchestrator", "role": "root", "status": "running",
                             "action": "planning the engagement", "calls": 0})
    if planning is not None:
        await _hand_over_queued(s, planning.id, run.id)
    return session, run


async def _hand_over_queued(s: AsyncSession, planning_id: str, run_id: str) -> None:
    """Messages the planner had not reached go to the run, which reads them at its first step."""
    while (msg := await chat_queue.deliver_next(s, planning_id, to_run=run_id)) is not None:
        if not await steer.push_steer(run_id, msg.text, attachments=msg.attachments, priority=msg.priority,
                                      message_id=msg.id):
            raise HTTPException(503, "The queued messages could not be passed to the run. Please try again.")


@router.post("/sessions/{sid}/start", response_model=StartSessionOutput)
async def start_session(sid: str, s: AsyncSession = Depends(db)) -> StartSessionOutput:
    session, run = await begin_run(s, sid)
    out = StartSessionOutput(session=await _session_schema(s, session), run=Run.model_validate(run))
    await s.commit()
    await queue.enqueue("run_engagement", run.id)
    return out


async def _planner_busy(s: AsyncSession, run) -> bool:
    if await chat_queue.waiting(s, run.id) or await steer.planning_running(run.id):
        return True
    last = await chat_repo.newest(s, run.id)
    return last is not None and last.role == "operator" and last.id not in ((run.planner or {}).get("seen") or [])


async def message_being_answered(s: AsyncSession, run) -> str | None:
    """The newest operator message the planner has not finished with."""
    session = await sessions_repo.get(s, run.session_id)
    if session is None or session.status != PLANNING or run.status != PLANNING:
        return None
    last = await chat_repo.last_for_run(s, run.id, "operator")
    return last.id if last is not None and last.id not in ((run.planner or {}).get("seen") or []) else None


async def planning_chat(s: AsyncSession, run, body: ChatSendInput) -> ChatMessage:
    if body.playbooks:
        raise HTTPException(422, "Playbooks apply once the run starts. Start the run, then attach them.")
    rid, sid = run.id, run.session_id
    text = body.text.strip()
    attachments = await chat_attachments(s, sid, body.attachments)
    await s.execute(select(RunRow.id).where(RunRow.id == rid).with_for_update())
    await s.refresh(run)
    session = await sessions_repo.get(s, sid)
    planning = session is not None and session.status == PLANNING and run.status == PLANNING
    busy = planning and await _planner_busy(s, run)
    claimed = planning and await runs_repo.drop_planner_key(s, rid, "confirm")
    files = [a for a in attachments or [] if not a.get("voice")]
    starting = claimed and not files and is_confirmation(text)
    if busy and not starting:
        waiting = await chat_queue.add(s, rid, text, attachments=attachments)
        await s.commit()
        await queue.enqueue("plan_turn", rid)
        return chat_queue.as_message(waiting)
    msg = await chat_repo.create(s, rid, "operator", text, attachments=attachments)
    schema = ChatMessage.model_validate(msg)
    await s.commit()
    await _publish(msg)
    if not planning:
        return schema
    if starting:
        try:
            _, started = await begin_run(s, sid)
            started_id = started.id
            await s.commit()
        except HTTPException as exc:
            await s.rollback()
            await _post_line(rid, f"The run cannot start yet. {exc.detail}")
            return schema
        except Exception:
            await s.rollback()
            get_logger("api.planning").exception("could not start session %s", sid)
            await _post_line(rid, "The run could not start. Try the Start run button again.")
            return schema
        await queue.enqueue("run_engagement", started_id)
        return schema
    await queue.enqueue("plan_turn", rid)
    return schema


@router.post("/runs/{rid}/planning/retry", status_code=204)
async def retry_planning(rid: str, s: AsyncSession = Depends(db)) -> None:
    run = await runs_repo.get(s, rid)
    if run is None or run.kind != runs_repo.PLANNING:
        raise HTTPException(404, "planning run not found")
    session = await sessions_repo.get(s, run.session_id)
    if session is None or session.status != PLANNING or run.status != PLANNING:
        raise HTTPException(409, "This session has already started.")
    await queue.enqueue("plan_turn", rid)
