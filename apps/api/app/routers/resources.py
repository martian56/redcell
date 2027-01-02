"""Per-session and per-run resources."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from redcell_core import attachments as attachment_files
from redcell_core import liveness, queue, steer
from redcell_core.bus import (
    browser_channel,
    bus,
    chat_channel,
    control_channel,
    interception_channel,
    shell_channel,
    shell_input_channel,
    vpn_control_channel,
)
from redcell_core.chat_feed import publish_message
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import checkpoint
from redcell_core.engine.browser import exclusion_error
from redcell_core.engine.context_window import context_policy
from redcell_core.engine.execution import proxy_env_from_url
from redcell_core.engine.planning import settings as draft
from redcell_core.engine.run.support import hide_url_login, proxy_url_with_creds
from redcell_core.engine.source_folder import source_problem
from redcell_core.events import emit
from redcell_core.logs import get_logger
from redcell_core.models import Session as SessionRow
from redcell_core.repositories import agents as agents_repo
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import chat_queue
from redcell_core.repositories import compactions as compactions_repo
from redcell_core.repositories import coverage as coverage_repo
from redcell_core.repositories import decisions as decisions_repo
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import finding_history as finding_history_repo
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import hosts as hosts_repo
from redcell_core.repositories import intel as intel_repo
from redcell_core.repositories import interceptions as interceptions_repo
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import loot as loot_repo
from redcell_core.repositories import proxies as proxies_repo
from redcell_core.repositories import proxy_entries as proxy_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import servers as servers_repo
from redcell_core.repositories import session_servers as session_servers_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.repositories import shells as shells_repo
from redcell_core.repositories import skills as skills_repo
from redcell_core.repositories import vpn_profiles as vpn_repo
from redcell_core.schemas import (
    Agent,
    AgentEdge,
    AgentGraph,
    AttachServerInput,
    BindEvidenceInput,
    BrowserControlInput,
    ChatMessage,
    ChatSendInput,
    CompactInput,
    CompactOutput,
    ContextCompaction,
    CoverageHostEntry,
    CoverageStats,
    CreateFindingInput,
    CreateRunInput,
    CreateSessionInput,
    Decision,
    EventMsg,
    EvidenceEntry,
    ExecutionSettings,
    Finding,
    FindingHistoryEntry,
    Host,
    IntelEntity,
    IntelGraph,
    IntelRelation,
    Listener,
    LlmSettings,
    LootItem,
    MergeFindingsInput,
    OpenShellInput,
    OperatorWait,
    PlanTask,
    ProxyEntry,
    RecentRun,
    ReplyInProgress,
    Run,
    RunContext,
    Session,
    SessionServer,
    SetActiveRunInput,
    SetFindingStatusInput,
    Shell,
    ShellWriteInput,
    StopReplyInput,
    UpdateFindingInput,
    UpdateSessionInput,
    User,
)
from redcell_core.security import current_login_id, current_user
from redcell_core.shell_output import pick_buffer
from redcell_core.signing import signed
from redcell_core.skills import skill_slug
from redcell_core.storage import storage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import background
from ..deps import ListParams, db, list_params
from ..model_choice import check_models

router = APIRouter(tags=["resources"], dependencies=[Depends(current_user)])


# ---- mappers ----
_WAITING_STATUSES = frozenset({"running", "paused", "queued"})


async def _operator_waits(s: AsyncSession, run_ids: list[str]) -> dict[str, OperatorWait]:
    if not run_ids:
        return {}
    questions = await steer.awaiting_many(run_ids)
    approvals = await interceptions_repo.pending_by_runs(s, run_ids)
    out: dict[str, OperatorWait] = {}
    for rid in run_ids:
        if rid in questions:
            approval = approvals.get(rid)
            out[rid] = OperatorWait(**questions[rid], pending_count=approval[1] if approval else 0)
        elif rid in approvals:
            ev, count = approvals[rid]
            out[rid] = OperatorWait(
                kind="approval",
                asked_at=ev.created_at,
                event_id=ev.id,
                tool_name=ev.tool_name,
                pending_count=count,
            )
    return out


async def _session_schemas(
    s: AsyncSession, rows: list[SessionRow], activity: dict[str, str] | None = None
) -> list[Session]:
    if not rows:
        return []
    sids = list(dict.fromkeys(row.id for row in rows))
    if activity is None:
        activity = await sessions_repo.last_activity(s, sids)
    totals, severities = await sessions_repo.open_finding_counts(s, sids)
    servers = await session_servers_repo.list_for_sessions(s, sids)
    statuses = await runs_repo.latest_statuses(s, sids)
    live_by_session = await runs_repo.live_ids_for_sessions(s, sids)
    all_live = list(dict.fromkeys(rid for sid in sids for rid in live_by_session.get(sid, ())))
    waits = await _operator_waits(s, all_live)
    out: list[Session] = []
    for row in rows:
        sch = Session.model_validate(row)
        sch.last_active_at = activity.get(row.id) or row.created_at
        sch.findings_count = totals.get(row.id, 0)
        sch.severity_counts = (
            dict(severities[row.id]) if row.id in severities else dict.fromkeys(sessions_repo.SEVERITIES, 0)
        )
        sch.servers = [SessionServer(server_id=a.server_id, role=a.role) for a in servers.get(row.id, ())]
        sch.run_status = statuses.get(row.id)
        live = live_by_session.get(row.id, ())
        waiting = (
            row.active_run_id
            if row.active_run_id in live and row.active_run_id in waits
            else next((rid for rid in live if rid in waits), None)
        )
        if waiting is not None:
            sch.waiting_run_id = waiting
            sch.waiting_for_operator = waits[waiting]
        out.append(sch)
    return out


async def _session_schema(s: AsyncSession, row, activity: dict[str, str] | None = None) -> Session:
    return (await _session_schemas(s, [row], activity=activity))[0]


def _listener_schema(row) -> Listener:
    return Listener(id=row.id, session_id=row.session_id, kind=row.kind, bind=row.bind,
                    status=row.status, sessions=row.sessions_count)


async def _get_session(s: AsyncSession, sid: str):
    row = await sessions_repo.get(s, sid)
    if row is None:
        raise HTTPException(404, "session not found")
    return row


async def _get_run(s: AsyncSession, rid: str):
    row = await runs_repo.get(s, rid)
    if row is None:
        raise HTTPException(404, "run not found")
    return row


async def _run_schemas(s: AsyncSession, rows) -> list[Run]:
    ids = [r.id for r in rows]
    finding_counts = await findings_repo.counts_by_run(s, ids)
    message_counts = await chat_repo.counts_by_run(s, ids)
    waits = await _operator_waits(s, [r.id for r in rows if r.status in _WAITING_STATUSES])
    out = []
    for r in rows:
        sch = Run.model_validate(r)
        sch.finding_count = finding_counts.get(r.id, 0)
        sch.message_count = message_counts.get(r.id, 0)
        sch.waiting_for_operator = waits.get(r.id)
        out.append(sch)
    return out


# ---- sessions ----
@router.get("/sessions", response_model=list[Session])
async def list_sessions(s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                        status: str | None = Query(None), kind: str | None = Query(None)) -> list[Session]:
    rows = await sessions_repo.list_all(s, status=status, kind=kind, q=p.q, limit=p.limit, offset=p.offset)
    return await _session_schemas(s, rows)


@router.get("/sessions/{sid}", response_model=Session)
async def get_session(sid: str, s: AsyncSession = Depends(db)) -> Session:
    return await _session_schema(s, await _get_session(s, sid))


async def _check_egress(s: AsyncSession, kind: str, proxy_id: str | None, vpn_profile_id: str | None) -> None:
    if proxy_id and vpn_profile_id:
        raise HTTPException(422, draft.PROXY_OR_VPN)
    if vpn_profile_id:
        if kind == "mobile":
            raise HTTPException(422, "A VPN is not available for mobile sessions.")
        if await vpn_repo.get(s, vpn_profile_id) is None:
            raise HTTPException(422, "That VPN profile does not exist.")
    if proxy_id and await proxies_repo.get(s, proxy_id) is None:
        raise HTTPException(422, f"There is no proxy with id {proxy_id}.")


async def _check_server(s: AsyncSession, server_id: str) -> None:
    if await servers_repo.get(s, server_id) is None:
        raise HTTPException(422, f"There is no server with id {server_id}.")


@router.post("/sessions", response_model=Session)
async def create_session(body: CreateSessionInput, s: AsyncSession = Depends(db)) -> Session:
    await _check_egress(s, body.kind, body.proxy_id, body.vpn_profile_id)
    if body.server_id:
        await _check_server(s, body.server_id)
    for sv in body.servers:
        await _check_server(s, sv.server_id)
        if sv.role not in session_servers_repo.VALID_ROLES:
            raise HTTPException(422, f"invalid server role: {sv.role}")
    if problem := source_problem(body.kind, body.source):
        raise HTTPException(422, problem)
    exclusions = [e.strip() for e in body.exclusions if e.strip()]
    if problem := draft.exclusion_problem(exclusions):
        raise HTTPException(422, problem)
    if body.noise_profile not in draft.NOISE:
        raise HTTPException(422, f"noise_profile must be one of {', '.join(draft.NOISE)}.")
    if body.model:
        await check_models(s, [(body.provider, body.model)])
    row = await sessions_repo.create(s, {
        "name": body.name, "client": body.client, "kind": body.kind, "source": body.source,
        "scope": body.scope, "targets": body.targets, "exclusions": exclusions,
        "roe": body.roe, "brief": body.brief,
        "status": "active", "server_id": body.server_id, "proxy_id": body.proxy_id or None,
        "vpn_profile_id": body.vpn_profile_id or None,
        "provider": body.provider, "model": body.model,
        "interception_mode": body.interception_mode, "noise_profile": body.noise_profile,
    })
    if body.server_id:
        await session_servers_repo.attach(s, row.id, body.server_id, "execution")
    for sv in body.servers:
        await session_servers_repo.attach(s, row.id, sv.server_id, sv.role)
    return await _session_schema(s, row)


_KEEP_ON_NULL = frozenset({
    "name", "client", "kind", "scope", "targets", "exclusions", "noise_profile", "interception_mode",
})


@router.patch("/sessions/{sid}", response_model=Session)
async def update_session(sid: str, body: UpdateSessionInput, s: AsyncSession = Depends(db)) -> Session:
    current = await _get_session(s, sid)
    current_vpn = current.vpn_profile_id
    current_exclusions = list(current.exclusions or [])
    sent = body.model_fields_set
    values = body.model_dump()
    changes = {k: values[k] for k in draft.FIELDS
               if k in sent and not (values[k] is None and k in _KEEP_ON_NULL)}
    if "servers" in changes:
        changes["servers"] = [x.model_dump() for x in body.servers or []]
    status = body.status if "status" in sent else None
    if status is not None:
        if status not in ("active", "archived"):
            raise HTTPException(422, "A session is either active or archived.")
        if current.status == "planning" and status == "active":
            raise HTTPException(422, "This session is still planning. Start the run to make it active.")
    if changes:
        catalog = await draft.load_catalog(s)
        clean, errors = draft.validate(changes, await draft.snapshot(s, current), catalog)
        if errors:
            raise HTTPException(422, " ".join(errors))
        await draft.apply(s, sid, clean)
    if status is not None:
        await sessions_repo.update(s, sid, {"status": status})
    row = await _get_session(s, sid)
    if status == "archived":
        await _release_kept_vpn(sid, "the session was archived")
    elif row.vpn_profile_id != current_vpn:
        await _release_kept_vpn(sid, "the session's VPN changed")
    next_exclusions = list(row.exclusions or [])
    if next_exclusions != current_exclusions:
        await _notify_browser_exclusions(sid, next_exclusions)
    return await _session_schema(s, row)


@router.post("/sessions/{sid}/vpn/reconnect", response_model=Session)
async def reconnect_vpn(sid: str, s: AsyncSession = Depends(db)) -> Session:
    row = await _get_session(s, sid)
    if not row.vpn_profile_id:
        raise HTTPException(409, "This session does not use a VPN.")
    live = await runs_repo.live_for_session(s, sid)
    running = [r for r in live if r.status in ("running", "paused")]
    if running:
        await bus.publish_json(control_channel(running[0].id), {"action": "vpn_reconnect"})
    elif (row.vpn_state or {}).get("kept"):
        await bus.publish_json(vpn_control_channel(), {"sessionId": sid, "action": "reconnect"})
    else:
        raise HTTPException(409, "The VPN connects when a run starts. Start or resume a run first.")
    return await _session_schema(s, row)


async def _release_kept_vpn(sid: str, reason: str) -> None:
    try:
        await bus.publish_json(vpn_control_channel(), {"sessionId": sid, "action": "disconnect", "reason": reason})
    except Exception:
        pass


async def _notify_browser_exclusions(sid: str, exclusions: list[str]) -> None:
    try:
        await bus.publish_json(browser_channel(sid), {"exclusions": exclusions})
    except Exception:
        pass


@router.post("/sessions/{sid}/vpn/disconnect", response_model=Session)
async def disconnect_vpn(sid: str, s: AsyncSession = Depends(db)) -> Session:
    row = await _get_session(s, sid)
    if not row.vpn_profile_id:
        raise HTTPException(409, "This session does not use a VPN.")
    for run in await runs_repo.live_for_session(s, sid):
        await bus.publish_json(control_channel(run.id), {"action": "vpn_disconnect"})
    await _release_kept_vpn(sid, "the operator disconnected it")
    return await _session_schema(s, row)


@router.delete("/sessions/{sid}", status_code=204)
async def delete_session(sid: str, s: AsyncSession = Depends(db)) -> None:
    if await sessions_repo.get(s, sid) is None:
        raise HTTPException(404, "session not found")
    await _refuse_live_runs(s, sid)
    kept: set[str] = set()
    failed: set[tuple[str, str]] = set()
    removed: set[tuple[str, str]] = set()
    for file in await files_repo.list_for_session(s, sid):
        key = (file.bucket, file.object_key)
        if key in failed:
            kept.add(file.id)
            continue
        try:
            if key not in removed and not await files_repo.shared_object(s, file):
                await storage.delete(file.bucket, file.object_key)
                removed.add(key)
        except Exception:
            get_logger("api.sessions").exception("could not delete file %s of session %s", file.id, sid)
            kept.add(file.id)
            failed.add(key)
            continue
        try:
            await storage.delete(settings.bucket_uploads, f"thumbs/{file.id}")
        except Exception:
            get_logger("api.sessions").warning("could not delete the thumbnail of file %s of session %s", file.id, sid)
        await files_repo.delete(s, file.id)
    for report in await reports_repo.list_for_session(s, sid):
        artifacts = {fmt: fid for fmt, fid in (report.artifacts or {}).items() if fid in kept}
        file_id = report.file_id if report.file_id in kept else None
        if artifacts or file_id:
            await reports_repo.update(s, report.id, {"artifacts": artifacts, "file_id": file_id})
        else:
            await reports_repo.delete(s, report.id)
    if kept:
        await s.commit()
        raise HTTPException(502, "Some files of this session could not be deleted. Try again.")
    # The files are gone for good, so a failure below keeps their rows deleted. The session stays
    # locked until the end: a run that starts in between would have lost its files.
    try:
        async with s.begin_nested():
            await checkpoint.forget(s, [run.id for run in await runs_repo.list_for_session(s, sid)])
            await sessions_repo.delete(s, sid)
    except Exception:
        await s.commit()
        raise
    await _release_kept_vpn(sid, "the session was deleted")


# ---- session servers (multi-server per session) ----
@router.get("/sessions/{sid}/servers", response_model=list[SessionServer])
async def list_session_servers(sid: str, s: AsyncSession = Depends(db)) -> list[SessionServer]:
    await _get_session(s, sid)
    rows = await session_servers_repo.list_for_session(s, sid)
    return [SessionServer(server_id=r.server_id, role=r.role) for r in rows]


@router.post("/sessions/{sid}/servers", response_model=list[SessionServer])
async def attach_session_server(sid: str, body: AttachServerInput,
                                s: AsyncSession = Depends(db)) -> list[SessionServer]:
    await _lock_session(s, sid)
    await _check_server(s, body.server_id)
    try:
        await session_servers_repo.attach(s, sid, body.server_id, body.role)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if body.role == "execution":
        await sessions_repo.update(s, sid, {"server_id": body.server_id})
    rows = await session_servers_repo.list_for_session(s, sid)
    return [SessionServer(server_id=r.server_id, role=r.role) for r in rows]


@router.delete("/sessions/{sid}/servers/{server_id}", response_model=list[SessionServer])
async def detach_session_server(sid: str, server_id: str, role: str = Query("execution"),
                                s: AsyncSession = Depends(db)) -> list[SessionServer]:
    await _lock_session(s, sid)
    session = await _get_session(s, sid)
    await session_servers_repo.detach(s, sid, server_id, role)
    if role == "execution" and session.server_id == server_id:
        await sessions_repo.update(s, sid, {"server_id": None})
    rows = await session_servers_repo.list_for_session(s, sid)
    return [SessionServer(server_id=r.server_id, role=r.role) for r in rows]


# ---- runs ----
@router.get("/sessions/{sid}/runs", response_model=list[Run])
async def list_runs(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                    status: str | None = Query(None)) -> list[Run]:
    await _get_session(s, sid)
    rows = await runs_repo.list_for_session(s, sid, status=status, q=p.q, limit=p.limit, offset=p.offset)
    return await _run_schemas(s, rows)


@router.get("/runs/recent", response_model=list[RecentRun])
async def recent_runs(s: AsyncSession = Depends(db),
                      limit: int = Query(8, ge=1, le=50)) -> list[RecentRun]:
    rows = await runs_repo.recent(s, limit)
    schemas = await _run_schemas(s, [r for r, _, _ in rows])
    return [RecentRun(**sch.model_dump(), session_name=name, last_activity_at=at)
            for sch, (_, name, at) in zip(schemas, rows, strict=True)]


@router.get("/runs/{rid}", response_model=Run)
async def get_run(rid: str, s: AsyncSession = Depends(db)) -> Run:
    return (await _run_schemas(s, [await _get_run(s, rid)]))[0]


async def _lock_session(s: AsyncSession, sid: str) -> None:
    if await s.scalar(select(SessionRow.id).where(SessionRow.id == sid).with_for_update()) is None:
        raise HTTPException(404, "session not found")


async def _refuse_live_runs(s: AsyncSession, sid: str) -> None:
    await _lock_session(s, sid)
    if await runs_repo.live_for_session(s, sid):
        raise HTTPException(409, "This session has a run in progress. Stop it before deleting the session.")


async def _ensure_no_other_live_run(s: AsyncSession, sid: str, allowed: str | None = None) -> None:
    await _lock_session(s, sid)
    if any(r.id != allowed for r in await runs_repo.live_for_session(s, sid)):
        raise HTTPException(409, "this session already has a run in progress; stop it or wait for it to finish")


@router.post("/sessions/{sid}/active-run", response_model=Session)
async def set_active_run(sid: str, body: SetActiveRunInput, s: AsyncSession = Depends(db)) -> Session:
    await _get_session(s, sid)
    run = await runs_repo.get(s, body.run_id)
    if run is None or run.session_id != sid:
        raise HTTPException(404, "run not found")
    await _ensure_no_other_live_run(s, sid, allowed=run.id)
    await sessions_repo.set_active_run(s, sid, run.id)
    return await _session_schema(s, await _get_session(s, sid))


async def _run_model(s: AsyncSession, session, body: CreateRunInput) -> tuple[str | None, str]:
    if body.provider and not body.model:
        raise HTTPException(422, "A provider needs a model.")
    if body.model:
        await check_models(s, [(body.provider, body.model)])
        if body.provider or body.model != session.model:
            return body.provider, body.model
        return session.provider, body.model
    if session.model:
        return session.provider, session.model
    latest = await runs_repo.latest_with_model(s, session.id)
    if latest is not None:
        return latest.provider, latest.model
    cfg = await settings_repo.get(s)
    base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
    if not base.model:
        raise HTTPException(422, "Choose a model for this run.")
    return base.provider, base.model


@router.post("/sessions/{sid}/runs", response_model=Run)
async def create_run(sid: str, body: CreateRunInput, s: AsyncSession = Depends(db)) -> Run:
    session = await _get_session(s, sid)
    if session.status == "planning":
        raise HTTPException(409, "This session is still planning. Start the run from the chat or Session settings.")
    await _ensure_no_other_live_run(s, sid)
    provider, model = await _run_model(s, session, body)
    name = body.name
    if not (name or "").strip():
        name = await runs_repo.default_name(s, sid, body.instruction, session.brief)
    run = await runs_repo.create(s, {"session_id": sid, "name": name, "status": "queued",
                                     "phase": "Reconnaissance", "model": model,
                                     "provider": provider, "instruction": body.instruction})
    await sessions_repo.set_active_run(s, sid, run.id)
    await agents_repo.add(s, {"run_id": run.id, "name": "orchestrator", "role": "root",
                             "status": "running", "action": body.instruction or "planning the engagement",
                             "calls": 0})
    schema = Run.model_validate(run)
    await s.commit()  # commit before enqueue; worker reads the run
    await queue.enqueue("run_engagement", run.id)
    return schema


async def _change_run_status(s: AsyncSession, run, status: str, allowed: tuple[str, ...], rule: str) -> None:
    changed = await runs_repo.change_status(s, run.id, status, allowed=allowed)
    await s.refresh(run)
    if not changed:
        raise HTTPException(409, f"{rule} This run is {run.status}.")


@router.post("/runs/{rid}/pause", response_model=Run)
async def pause_run(rid: str, s: AsyncSession = Depends(db)) -> Run:
    run = await _get_run(s, rid)
    await _change_run_status(s, run, "paused", ("running",), "Only a running run can be paused.")
    schema = Run.model_validate(run)
    await s.commit()
    await bus.publish_json(control_channel(rid), {"action": "pause"})
    return schema


@router.post("/runs/{rid}/resume", response_model=Run)
async def resume_run(rid: str, s: AsyncSession = Depends(db)) -> Run:
    run = await _get_run(s, rid)
    await _lock_session(s, run.session_id)
    await s.refresh(run, with_for_update=True)
    if run.status not in runs_repo.LIVE_STATUSES and runs_repo.over_budget(run.tokens, run.budget_tokens):
        raise HTTPException(409, _OUT_OF_TOKENS)
    if run.kind == runs_repo.PLANNING and run.status != runs_repo.PLANNING:
        raise HTTPException(409, "A planning chat cannot be resumed as a run.")
    if run.status in _RESUMABLE_STATUSES:
        await _ensure_no_other_live_run(s, run.session_id, allowed=rid)
    was_paused = run.status == "paused"
    await _change_run_status(s, run, "running", _RESUMABLE_STATUSES,
                             "Only a paused, stopped or failed run can be resumed.")
    schema = Run.model_validate(run)
    try:
        await bus.publish_json(control_channel(rid), {"action": "resume"})
        owned = await liveness.has_owner(rid)
        if was_paused and owned:
            await queue.enqueue("run_engagement", rid, defer_by=liveness.LEASE_TTL)
        else:
            if not was_paused and owned:
                await liveness.mark_restart(rid)
            await queue.enqueue("run_engagement", rid)
    except Exception as exc:
        get_logger("api.runs").exception("could not resume run %s", rid)
        raise HTTPException(503, _RESUME_LOST) from exc
    await s.commit()
    return schema


@router.post("/runs/{rid}/stop", response_model=Run)
async def stop_run(rid: str, s: AsyncSession = Depends(db)) -> Run:
    run = await _get_run(s, rid)
    await _change_run_status(s, run, "stopped", runs_repo.LIVE_STATUSES,
                             "Only a queued, running or paused run can be stopped.")
    cancelled = await interceptions_repo.decide_pending_for_run(s, rid, "denied", "system")
    schema = Run.model_validate(run)
    await s.commit()
    await steer.set_awaiting(rid, False)
    await steer.clear_approved_tools(rid)
    for ev in cancelled:
        channel = interception_channel(ev.id)
        await bus.publish_json(channel, signed(channel, {"status": "denied"}))
    await liveness.clear_restart(rid)
    await bus.publish_json(control_channel(rid), {"action": "stop"})
    return schema


@router.post("/sessions/{sid}/browser/start")
async def browser_start(sid: str, s: AsyncSession = Depends(db)) -> dict[str, object]:
    """Boot the browser stack in the session's container so the operator can view
    it even before the agent browses. Needs an active run (the container exists
    only while a run executes); local sessions only for now."""
    session = await _get_session(s, sid)
    proxy_env: dict[str, str] = {}
    if session.proxy_id:
        proxy = await proxies_repo.get(s, session.proxy_id)
        if proxy is None:
            return {
                "ok": False,
                "detail": "The proxy picked for this session no longer exists. Pick another one in the session settings.",
                "owner": await steer.get_browser_owner(sid),
            }
        secret = await proxies_repo.get_secret(s, session.proxy_id)
        proxy_env = proxy_env_from_url(proxy_url_with_creds(proxy, secret))
    started = await _start_browser(session, proxy_env=proxy_env)
    return {**started, "owner": await steer.get_browser_owner(sid)}


async def _docker_exec(
    container: str,
    *args: str,
    env: dict[str, str] | None = None,
    timeout: float = 30,
) -> tuple[bool, str]:
    env_args: list[str] = []
    for key, value in (env or {}).items():
        env_args += ["-e", f"{key}={value}"]
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "exec", *env_args, container, *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as exc:
        return False, str(exc)[:200]
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        # wait_for cancels communicate() but leaves docker exec running; kill and reap it.
        try:
            proc.kill()
        except Exception:
            pass
        await proc.wait()
        return False, "browser start timed out"
    except Exception as exc:
        return False, str(exc)[:200]
    ok = proc.returncode == 0
    raw = out.decode(errors="replace") if out else ""
    if not ok and "No such container" in raw:
        return False, "no running container for this session; start a run first"
    return ok, raw


def _last_json_object(text: str) -> dict[str, object]:
    for line in reversed([ln for ln in text.splitlines() if ln.strip()]):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


async def _start_browser(session: SessionRow, *, proxy_env: dict[str, str] | None = None) -> dict[str, object]:
    if session.server_id:
        return {"ok": False, "detail": "live browser view is local-only for now"}
    container = f"redcell-exec-{session.id[:12]}"
    exclusions = [str(e).strip() for e in (session.exclusions or []) if str(e).strip()]
    ok, raw = await _docker_exec(container, "rc-browser", "exclusions", json.dumps(exclusions))
    parsed = _last_json_object(raw) if ok else {}
    if exclusions and not ok:
        return {"ok": False, "detail": hide_url_login(raw)[-200:]}
    if exclusions and not parsed.get("ok"):
        return {"ok": False, "detail": hide_url_login(exclusion_error(parsed.get("error") or raw[-200:]))[:200]}
    ok, raw = await _docker_exec(container, "rc-browserd", "start", env=proxy_env)
    return {"ok": ok, "detail": hide_url_login(raw)[-200:]}


@router.post("/sessions/{sid}/browser/control")
async def browser_control(
    sid: str,
    body: BrowserControlInput,
    login_id: str | None = Depends(current_login_id),
    s: AsyncSession = Depends(db),
) -> dict[str, str | int | None]:
    await _get_session(s, sid)
    state = await steer.set_browser_state_with_rev(
        sid, body.owner, body.claim, if_held=body.if_held, login_id=login_id,
    )
    if state is None:
        raise HTTPException(503, "could not persist browser control; retry")
    owner, claim, rev = state
    # Publish only after the durable write succeeds (live update; the worker reads the durable value authoritatively).
    await bus.publish_json(browser_channel(sid), {"owner": owner, "claim": claim, "rev": rev})
    return {"owner": owner, "claim": claim, "rev": rev}


# ---- agents ----
@router.get("/runs/{rid}/agents", response_model=AgentGraph)
async def agent_graph(rid: str, s: AsyncSession = Depends(db)) -> AgentGraph:
    await _get_run(s, rid)
    nodes, edges = await agents_repo.graph(s, rid)
    return AgentGraph(
        nodes=[Agent.model_validate(n) for n in nodes],
        edges=[AgentEdge(**{"from": e.from_id, "to": e.to_id}) for e in edges],
    )


@router.get("/runs/{rid}/context", response_model=RunContext)
async def run_context(rid: str, s: AsyncSession = Depends(db)) -> RunContext:
    run = await _get_run(s, rid)
    agent = await agents_repo.root(s, rid)
    cfg = await settings_repo.get(s)
    limits = ExecutionSettings(**(cfg.execution or {}))
    provider = run.provider or LlmSettings(**(cfg.llm or {})).provider
    policy = context_policy(provider, run.model, limits, agent.context_window if agent else None)
    return RunContext(run_id=rid, agent=Agent.model_validate(agent) if agent else None,
                      auto_compact=limits.auto_compact, compact_at_tokens=policy.trigger,
                      pending=await steer.compact_requested(rid) or await steer.compacting(rid))


@router.get("/runs/{rid}/compactions", response_model=list[ContextCompaction])
async def list_compactions(rid: str, s: AsyncSession = Depends(db)) -> list[ContextCompaction]:
    await _get_run(s, rid)
    return [ContextCompaction.model_validate(row) for row in await compactions_repo.list_for_run(s, rid)]


@router.post("/runs/{rid}/compact", response_model=CompactOutput, status_code=202)
async def compact_context(rid: str, body: CompactInput, s: AsyncSession = Depends(db)) -> CompactOutput:
    """Compact the main agent's context: before its next step when the run is live, right away when it is not."""
    run = await _get_run(s, rid)
    agent = await agents_repo.root(s, rid)
    if agent is None or not agent.context_tokens:
        raise HTTPException(409, "There is nothing to compact yet.")
    if not await steer.request_compact(rid, body.focus):
        raise HTTPException(503, "Could not ask the run to compact its context. Try again.")
    try:
        await emit(bus, rid, "operator", "compaction", json.dumps(
            {"state": "requested", "agent": agent.name, "focus": (body.focus or "").strip()}))
    except Exception:
        get_logger("api.runs").warning("could not record a compaction request for run %s", rid, exc_info=True)
    await s.refresh(run)
    live = run.status in runs_repo.LIVE_STATUSES
    if not live:
        await queue.enqueue("compact_run", rid)
    return CompactOutput(status="next_step" if live else "started")


@router.get("/agents/{aid}", response_model=Agent)
async def get_agent(aid: str, s: AsyncSession = Depends(db)) -> Agent:
    row = await agents_repo.get(s, aid)
    if row is None:
        raise HTTPException(404, "agent not found")
    return Agent.model_validate(row)


# ---- findings ----
@router.get("/sessions/{sid}/findings", response_model=list[Finding])
async def list_findings(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                        severity: str | None = Query(None), status: str | None = Query(None),
                        agent_id: str | None = Query(None, alias="agentId")) -> list[Finding]:
    await _get_session(s, sid)
    owner = await agents_repo.get(s, agent_id) if agent_id else None
    if agent_id and owner is None:
        return []
    rows = await findings_repo.list_for_session(s, sid, severity=severity, status=status, owner=owner,
                                                q=p.q, limit=p.limit, offset=p.offset)
    return [Finding.model_validate(f) for f in rows]


@router.post("/sessions/{sid}/findings", response_model=Finding)
async def create_finding(
    sid: str,
    body: CreateFindingInput,
    user: User = Depends(current_user),
    s: AsyncSession = Depends(db),
) -> Finding:
    await _get_session(s, sid)
    data = body.model_dump()
    data["session_id"] = sid
    data["run_id"] = None
    try:
        row = await findings_repo.create(s, data, actor=user.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Finding.model_validate(row)


@router.get("/findings/{fid}", response_model=Finding)
async def get_finding(fid: str, s: AsyncSession = Depends(db)) -> Finding:
    row = await findings_repo.get(s, fid)
    if row is None:
        raise HTTPException(404, "finding not found")
    return Finding.model_validate(row)


@router.patch("/findings/{fid}", response_model=Finding)
async def update_finding(
    fid: str,
    body: UpdateFindingInput,
    user: User = Depends(current_user),
    s: AsyncSession = Depends(db),
) -> Finding:
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    try:
        row = await findings_repo.update(s, fid, changes, actor=user.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "finding not found")
    return Finding.model_validate(row)


@router.get("/findings/{fid}/history", response_model=list[FindingHistoryEntry])
async def finding_history(fid: str, s: AsyncSession = Depends(db)) -> list[FindingHistoryEntry]:
    if await findings_repo.get(s, fid) is None:
        raise HTTPException(404, "finding not found")
    rows = await finding_history_repo.list_for_finding(s, fid)
    return [FindingHistoryEntry.model_validate(r) for r in rows]


@router.post("/findings/{fid}/verify", response_model=Finding)
async def verify_finding(
    fid: str,
    user: User = Depends(current_user),
    s: AsyncSession = Depends(db),
) -> Finding:
    row = await findings_repo.verify(s, fid, actor=user.username)
    if row is None:
        raise HTTPException(404, "finding not found")
    return Finding.model_validate(row)


@router.post("/findings/{fid}/status", response_model=Finding)
async def set_finding_status(
    fid: str,
    body: SetFindingStatusInput,
    user: User = Depends(current_user),
    s: AsyncSession = Depends(db),
) -> Finding:
    try:
        row = await findings_repo.set_status(s, fid, body.status, actor=user.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "finding not found")
    return Finding.model_validate(row)


@router.post("/findings/{fid}/merge", response_model=Finding)
async def merge_findings(
    fid: str,
    body: MergeFindingsInput,
    user: User = Depends(current_user),
    s: AsyncSession = Depends(db),
) -> Finding:
    row = await findings_repo.merge(s, fid, body.duplicate_ids, actor=user.username)
    if row is None:
        raise HTTPException(404, "finding not found")
    return Finding.model_validate(row)


@router.post("/sessions/{sid}/findings/{fid}/retest", response_model=Finding)
async def retest_finding(sid: str, fid: str, s: AsyncSession = Depends(db)) -> Finding:
    await _get_session(s, sid)
    row = await findings_repo.get(s, fid)
    if row is None or row.session_id != sid:
        raise HTTPException(404, "finding not found")
    await s.commit()
    await queue.enqueue("retest_finding", fid)
    return Finding.model_validate(row)


@router.post("/sessions/{sid}/findings/retest-all")
async def retest_all_findings(sid: str, s: AsyncSession = Depends(db)) -> dict[str, int]:
    await _get_session(s, sid)
    rows = await findings_repo.list_for_session(s, sid)
    ids = [f.id for f in rows if f.status != "dismissed"]
    if ids:
        await queue.enqueue("retest_findings", sid, ids)
    return {"queued": len(ids)}


# ---- shells ----
@router.get("/sessions/{sid}/shells", response_model=list[Shell])
async def list_shells(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                      kind: str | None = Query(None), status: str | None = Query(None)) -> list[Shell]:
    await _get_session(s, sid)
    rows = await shells_repo.list_for_session(s, sid, kind=kind, status=status,
                                              q=p.q, limit=p.limit, offset=p.offset)
    out: list[Shell] = []
    for sh in rows:
        schema = Shell.model_validate(sh)
        live, schema.buffer_end, schema.buffer_stream = await bus.shell_snapshot(sh.id)
        schema.buffer = pick_buffer(live, sh.buffer)
        out.append(schema)
    return out


@router.post("/sessions/{sid}/shells", response_model=Shell)
async def open_shell(sid: str, body: OpenShellInput, s: AsyncSession = Depends(db)) -> Shell:
    await _get_session(s, sid)
    row = await shells_repo.create(s, {"session_id": sid, "kind": body.kind, "label": body.label or body.kind,
                                       "status": "running" if body.kind in ("tool", "reverse", "interactive") else "idle",
                                       "pty": body.kind in ("interactive", "reverse")})
    schema = Shell.model_validate(row)
    if body.kind == "interactive":
        # operator terminal driven by the worker
        await s.commit()
        await queue.enqueue("operate_shell", row.id)
    return schema


@router.post("/shells/{shell_id}/write")
async def write_shell(shell_id: str, body: ShellWriteInput, s: AsyncSession = Depends(db)) -> dict[str, bool]:
    sh = await shells_repo.get(s, shell_id)
    if sh is None:
        raise HTTPException(404, "shell not found")
    if sh.kind == "reverse" and sh.status == "closed":
        raise HTTPException(409, "this reverse shell is closed; its connection is gone and it cannot take input")
    if sh.kind == "interactive" and sh.status == "closed":
        raise HTTPException(409, "this terminal is closed and cannot take input; open a new one")
    if sh.kind not in ("reverse", "interactive"):
        # Line-mode echo for non-PTY shells (reverse shells echo remotely, the
        # operator shell echoes as it consumes input).
        # DEL translated to backspace-space-backspace to erase.
        await bus.publish(shell_channel(shell_id), body.data.replace("\x7f", "\b \b"))
    await bus.publish(shell_input_channel(shell_id), body.data)
    return {"ok": True}


@router.delete("/shells/{shell_id}", status_code=204)
async def close_shell(shell_id: str, s: AsyncSession = Depends(db)) -> None:
    if not await shells_repo.delete(s, shell_id):
        raise HTTPException(404, "shell not found")
    await bus.clear_shell_buffer(shell_id)


# ---- listeners ----
@router.get("/sessions/{sid}/listeners", response_model=list[Listener])
async def list_listeners(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                         status: str | None = Query(None)) -> list[Listener]:
    await _get_session(s, sid)
    rows = await listeners_repo.list_for_session(s, sid, status=status, q=p.q, limit=p.limit, offset=p.offset)
    return [_listener_schema(row) for row in rows]


# ---- proxy history / hosts / loot ----
@router.get("/sessions/{sid}/proxy", response_model=list[ProxyEntry])
async def proxy_history(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                        method: str | None = Query(None)) -> list[ProxyEntry]:
    await _get_session(s, sid)
    rows = await proxy_repo.list_for_session(s, sid, method=method, q=p.q, limit=p.limit, offset=p.offset)
    return [ProxyEntry.model_validate(p_) for p_ in rows]


@router.get("/sessions/{sid}/findings/{fid}/evidence", response_model=list[EvidenceEntry])
async def finding_evidence(sid: str, fid: str, s: AsyncSession = Depends(db)) -> list[EvidenceEntry]:
    await _get_session(s, sid)
    row = await findings_repo.get(s, fid)
    if row is None or row.session_id != sid:
        raise HTTPException(404, "finding not found")
    entries = await proxy_repo.for_finding(s, fid)
    return [EvidenceEntry(
        id=e.id, method=e.method, url=e.url, status=e.status,
        content_type=e.content_type, request_headers=e.request_headers,
        request_body=e.request_body, response_headers=e.response_headers,
        response_body=e.response_body, finding_id=e.finding_id,
        finding_title=row.title, ts=e.ts,
    ) for e in entries]


@router.post("/sessions/{sid}/findings/{fid}/evidence/bind", response_model=list[EvidenceEntry])
async def bind_evidence(sid: str, fid: str, body: BindEvidenceInput,
                        s: AsyncSession = Depends(db)) -> list[EvidenceEntry]:
    await _get_session(s, sid)
    row = await findings_repo.get(s, fid)
    if row is None or row.session_id != sid:
        raise HTTPException(404, "finding not found")
    await proxy_repo.bind_to_finding(s, sid, body.entry_ids, fid)
    entries = await proxy_repo.for_finding(s, fid)
    return [EvidenceEntry(
        id=e.id, method=e.method, url=e.url, status=e.status,
        content_type=e.content_type, request_headers=e.request_headers,
        request_body=e.request_body, response_headers=e.response_headers,
        response_body=e.response_body, finding_id=e.finding_id,
        finding_title=row.title, ts=e.ts,
    ) for e in entries]


@router.get("/sessions/{sid}/hosts", response_model=list[Host])
async def hosts(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                source: str | None = Query(None)) -> list[Host]:
    await _get_session(s, sid)
    rows = await hosts_repo.list_for_session(s, sid, source=source, q=p.q, limit=p.limit, offset=p.offset)
    return [Host.model_validate(h) for h in rows]


@router.get("/sessions/{sid}/loot", response_model=list[LootItem])
async def loot(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
               kind: str | None = Query(None)) -> list[LootItem]:
    await _get_session(s, sid)
    rows = await loot_repo.list_for_session(s, sid, kind=kind, q=p.q, limit=p.limit, offset=p.offset)
    return [LootItem.model_validate(x) for x in rows]


@router.get("/sessions/{sid}/intel", response_model=IntelGraph)
async def intel(sid: str, s: AsyncSession = Depends(db)) -> IntelGraph:
    await _get_session(s, sid)
    entities, relations = await intel_repo.list_for_session(s, sid)
    return IntelGraph(
        entities=[IntelEntity.model_validate(e) for e in entities],
        relations=[IntelRelation(from_id=r.from_id, to_id=r.to_id, label=r.label) for r in relations],
    )


# ---- coverage ----
@router.get("/sessions/{sid}/coverage", response_model=CoverageStats)
async def coverage_stats(sid: str, s: AsyncSession = Depends(db)) -> CoverageStats:
    await _get_session(s, sid)
    data = await coverage_repo.stats(s, sid)
    return CoverageStats(**data)


@router.get("/sessions/{sid}/coverage/hosts", response_model=list[CoverageHostEntry])
async def coverage_hosts(sid: str, s: AsyncSession = Depends(db)) -> list[CoverageHostEntry]:
    await _get_session(s, sid)
    rows = await coverage_repo.by_host(s, sid)
    return [CoverageHostEntry(**r) for r in rows]


# ---- chat + events ----
@router.get("/runs/{rid}/chat", response_model=list[ChatMessage])
async def chat_history(rid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                       role: str | None = Query(None)) -> list[ChatMessage]:
    await _get_run(s, rid)
    rows = await chat_repo.list_for_run(s, rid, role=role, q=p.q, limit=p.limit, offset=p.offset)
    return [ChatMessage.model_validate(c) for c in rows]


@router.get("/sessions/{sid}/chat", response_model=list[ChatMessage])
async def session_chat_history(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                               role: str | None = Query(None)) -> list[ChatMessage]:
    await _get_session(s, sid)
    rows = await chat_repo.list_for_session(s, sid, role=role, q=p.q, limit=p.limit, offset=p.offset)
    return [ChatMessage.model_validate(c) for c in rows]


@router.get("/runs/{rid}/events", response_model=list[EventMsg])
async def run_events(rid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                     source: str | None = Query(None), type: str | None = Query(None),
                     agent_id: str | None = Query(None, alias="agentId")) -> list[EventMsg]:
    await _get_run(s, rid)
    owner = await agents_repo.get(s, agent_id) if agent_id else None
    if agent_id and (owner is None or owner.run_id != rid):
        return []
    rows = await events_repo.list_for_run(s, rid, source=source, type=type, owner=owner,
                                          q=p.q, limit=p.limit, offset=p.offset)
    return [EventMsg.model_validate(e) for e in rows]


@router.get("/sessions/{sid}/events", response_model=list[EventMsg])
async def session_events(sid: str, s: AsyncSession = Depends(db), p: ListParams = Depends(list_params),
                         type: str | None = Query(None)) -> list[EventMsg]:
    await _get_session(s, sid)
    rows = await events_repo.list_for_session(s, sid, type=type, q=p.q, limit=p.limit, offset=p.offset)
    return [EventMsg.model_validate(e) for e in rows]


@router.get("/runs/{rid}/plan", response_model=list[PlanTask])
async def run_plan(rid: str, s: AsyncSession = Depends(db)) -> list[PlanTask]:
    run = await _get_run(s, rid)
    return [PlanTask.model_validate(t) for t in run.plan or []]


@router.get("/runs/{rid}/decisions", response_model=list[Decision])
async def run_decisions(rid: str, s: AsyncSession = Depends(db),
                        p: ListParams = Depends(list_params), newest: bool = Query(False),
                        agent_id: str | None = Query(None, alias="agentId")) -> list[Decision]:
    await _get_run(s, rid)
    owner = await agents_repo.get(s, agent_id) if agent_id else None
    if agent_id and (owner is None or owner.run_id != rid):
        return []
    rows = await decisions_repo.list_for_run(s, rid, owner=owner, newest=newest, limit=p.limit, offset=p.offset)
    return [Decision.model_validate(d) for d in rows]


async def _resolve_playbooks(s: AsyncSession, run, requested: list[str] | None) -> list[str]:
    """Canonical names of the playbooks attached to a message, or a 422 naming the first that
    is unknown, turned off, or not meant for this session's kind."""
    if not requested:
        return []
    session = await sessions_repo.get(s, run.session_id)
    kind = (session.kind if session is not None else None) or "general"
    available = {}
    for skill in await skills_repo.effective(s):
        available.setdefault(skill_slug(skill.name), skill)
        available[skill.name.lower()] = skill
    names: list[str] = []
    for raw in requested:
        key = str(raw).strip().lstrip("/").lower()
        if not key:
            continue
        skill = available.get(key)
        if skill is None:
            raise HTTPException(422, f"Unknown playbook: {str(raw).strip()}")
        if skill.kinds and kind not in skill.kinds:
            raise HTTPException(422, f"The {skill.name} playbook does not apply to {kind} sessions")
        if skill.name not in names:
            names.append(skill.name)
    return names


@router.post("/runs/{rid}/chat", response_model=ChatMessage)
async def chat_send(rid: str, body: ChatSendInput, s: AsyncSession = Depends(db)) -> ChatMessage:
    run = await _get_run(s, rid)
    if run.kind == runs_repo.PLANNING:
        from .planning import planning_chat
        return await planning_chat(s, run, body)
    playbooks = await _resolve_playbooks(s, run, body.playbooks)
    att_dicts = await chat_attachments(s, run.session_id, body.attachments)
    answering = await steer.awaiting_token(rid)
    awaiting = answering is not None
    live = run.status in _LIVE_STATUSES or run.status == "paused"
    turn = None if awaiting or live else await steer.begin_answering(rid)
    try:
        if not awaiting and not (live and body.priority):
            busy = await steer.answering(rid) if live else turn is None
            if busy or await chat_queue.waiting(s, rid):
                waiting = await chat_queue.add(s, rid, body.text, attachments=att_dicts,
                                               priority=body.priority, playbooks=playbooks)
                await s.commit()
                background.spawn(_answer_waiting(rid))
                return chat_queue.as_message(waiting)
        schema, reply = await _send_now(s, run, body, att_dicts, playbooks, answering, live)
        if reply is not None:
            background.spawn(_in_turn(rid, turn, reply, schema.id) if turn else reply)
            turn = None
        return schema
    finally:
        if turn:
            await steer.end_answering(rid, turn)


async def _send_now(s: AsyncSession, run, body: ChatSendInput, att_dicts: list[dict] | None,
                    playbooks: list[str], answering: str | None, live: bool):
    """Save and show an operator message. Returns it with the work that answers it, or None when it
    was the answer to an open question."""
    rid = run.id
    awaiting = answering is not None
    reopening = bool(playbooks) and not runs_repo.over_budget(run.tokens, run.budget_tokens)
    queued = not awaiting and (live or reopening)
    msg = await chat_repo.create(s, rid, "operator", body.text,
                                 attachments=att_dicts, priority=body.priority,
                                 playbooks=playbooks)
    schema = ChatMessage.model_validate(msg)
    if queued and not await _queue_directive(rid, body.text, attachments=att_dicts,
                                             priority=body.priority, playbooks=playbooks,
                                             message_id=msg.id):
        raise HTTPException(503, _STEER_LOST)
    if not awaiting and not queued:
        await chat_queue.hold(s, msg)
    await s.commit()
    answered = awaiting and await steer.clear_awaiting_if(rid, answering)
    channel = chat_channel(rid)
    await bus.publish_json(channel, signed(channel, {
        "id": msg.id, "runId": rid, "role": "operator", "text": body.text,
        "options": None, "attachments": att_dicts, "priority": body.priority,
        "playbooks": playbooks or None, "ts": msg.ts,
    }))

    if answered:
        return schema, None
    return schema, _answer_chat(rid, body.text, attachments=att_dicts,
                                priority=body.priority, playbooks=playbooks, queued=queued,
                                message_id=msg.id)


@router.get("/runs/{rid}/chat/queue", response_model=list[ChatMessage])
async def chat_waiting(rid: str, s: AsyncSession = Depends(db)) -> list[ChatMessage]:
    await _get_run(s, rid)
    return [chat_queue.as_message(row) for row in await chat_queue.list_for_run(s, rid)]


@router.delete("/runs/{rid}/chat/queue/{mid}", status_code=204)
async def chat_unqueue(rid: str, mid: str, s: AsyncSession = Depends(db)) -> None:
    await _get_run(s, rid)
    if not await chat_queue.remove(s, rid, mid):
        raise HTTPException(409, "This message is no longer in the queue.")
    await s.commit()


_NO_REPLY = "There is no reply in progress to stop."


async def _message_being_answered(s: AsyncSession, run) -> str | None:
    """The operator message whose reply can be stopped. What a run was sent while live has no reply of its own, but
    one begun before a resume goes on, so the held message counts and not the run's status."""
    if run.kind == runs_repo.PLANNING:
        from .planning import message_being_answered
        return await message_being_answered(s, run)
    if not await steer.answering(run.id):
        return None
    held = await chat_queue.unanswered(s, run.id)
    return held.id if held is not None else None


@router.get("/runs/{rid}/chat/reply", response_model=ReplyInProgress)
async def chat_reply_in_progress(rid: str, s: AsyncSession = Depends(db)) -> ReplyInProgress:
    """The operator message being answered, until its whole turn is over. What the planner says between two steps
    does not end it."""
    run = await _get_run(s, rid)
    if run.kind == runs_repo.PLANNING and not await steer.planning_running(rid):
        return ReplyInProgress()
    return ReplyInProgress(message_id=await _message_being_answered(s, run))


@router.post("/runs/{rid}/chat/stop", status_code=204)
async def chat_stop(rid: str, body: StopReplyInput, s: AsyncSession = Depends(db)) -> None:
    """Stop the reply in progress. On a running run this also cancels the commands that are running, and the run
    carries on."""
    run = await _get_run(s, rid)
    target = await _message_being_answered(s, run)
    running = run.kind != runs_repo.PLANNING and run.status == "running"
    if target is not None and body.message_id in (None, target):
        if not await steer.stop_reply(rid, target):
            raise HTTPException(503, "The reply could not be stopped. Please try again.")
    elif not running:
        raise HTTPException(409, _NO_REPLY)
    if running:
        await bus.publish_json(control_channel(rid), {"action": "interrupt"})
        await _post_assistant_line(rid, "Any running commands were cancelled. The run continues.",
                                   {"type": "stopped"})
    if run.kind == runs_repo.PLANNING:
        await queue.enqueue("plan_turn", rid)


@router.post("/runs/{rid}/chat/queue/{mid}/send", status_code=204)
async def chat_send_queued(rid: str, mid: str, s: AsyncSession = Depends(db)) -> None:
    """Deliver a queued message now: it goes ahead of the others and the reply in progress is stopped."""
    run = await _get_run(s, rid)
    if not await chat_queue.move_to_front(s, rid, mid):
        raise HTTPException(409, "This message is no longer in the queue.")
    await s.refresh(run)
    target = await _message_being_answered(s, run)
    await s.commit()
    if target is not None and not await steer.stop_reply(rid, target):
        raise HTTPException(503, "The reply could not be stopped. The message is next in the queue.")
    if run.kind == runs_repo.PLANNING:
        await queue.enqueue("plan_turn", rid)
    else:
        background.spawn(_answer_waiting(rid))


QUEUE_POLL = 0.5
QUEUE_RETRY = 5


async def _in_turn(rid: str, turn: str, reply, message_id: str) -> None:
    try:
        async with steer.keeping_answering(rid, turn):
            await reply
            await _settle(message_id)
        return
    except steer.AnsweringLost:
        get_logger("api.chat").warning("lost the chat of run %s during a reply, which will be given again", rid)
    except Exception:
        get_logger("api.chat").exception("could not finish a reply in run %s, which will be given again", rid)
        await asyncio.sleep(QUEUE_RETRY)
    await _answer_waiting(rid)


async def _settle(message_id: str) -> None:
    async with session_scope() as s:
        await chat_queue.answered(s, message_id)


async def _answer_next(rid: str) -> bool:
    """Answer the message whose reply was cut off, or deliver the oldest queued one and answer that. False when
    none is left."""
    async with session_scope() as s:
        msg = cut_off = await chat_queue.unanswered(s, rid)
        if msg is None:
            msg = await chat_queue.deliver_next(s, rid, keep=True)
    if msg is None:
        return False
    answered = False
    if cut_off is None:
        question = await steer.awaiting_token(rid)
        try:
            claimed = await steer.clear_awaiting_if(rid, question)
            await publish_message(bus, msg)
            answered = claimed
        except Exception:
            get_logger("api.chat").warning("could not show a queued message in run %s", rid, exc_info=True)
    if not answered:
        await _answer_chat(rid, msg.text, attachments=msg.attachments, priority=msg.priority,
                           playbooks=msg.playbooks, message_id=msg.id)
    await _settle(msg.id)
    return True


async def _answer_waiting(rid: str) -> None:
    """Answer the queued messages of a run one after another, each once the reply before it is done."""
    while True:
        turn = await steer.wait_to_answer(rid)
        if turn is None:
            await asyncio.sleep(QUEUE_POLL)
            continue
        try:
            async with steer.keeping_answering(rid, turn):
                if not await _answer_next(rid):
                    return
        except Exception:
            get_logger("api.chat").exception("could not deliver a queued message in run %s", rid)
            await asyncio.sleep(QUEUE_RETRY)


async def resume_waiting_chats() -> None:
    """Pick up the messages that were still queued or being answered when the API stopped."""
    try:
        async with session_scope() as s:
            waiting = await chat_queue.runs_waiting(s)
    except Exception:
        get_logger("api.chat").warning("could not look for queued messages", exc_info=True)
        return
    for rid in waiting:
        background.spawn(_answer_waiting(rid))


async def chat_attachments(s: AsyncSession, session_id: str, items) -> list[dict] | None:
    """The attachments of an operator message, rebuilt from this session's file rows."""
    if not items:
        return None
    raw = [a.model_dump(by_alias=True) if hasattr(a, "model_dump") else dict(a) for a in items]
    try:
        return await attachment_files.for_message(s, session_id, raw) or None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


async def _post_assistant_line(rid: str, text: str, card: dict | None = None, *,
                               answers: str | None = None) -> None:
    """Post a line in the chat. `answers` names the operator message it replies to, which is settled in the same
    transaction, so a restart neither drops the reply nor repeats it."""
    async with session_scope() as s:
        m = await chat_repo.create(s, rid, "assistant", text, card=card)
        if answers:
            await chat_queue.answered(s, answers)
        payload = {"id": m.id, "runId": rid, "role": "assistant", "text": text,
                   "options": None, "attachments": None, "priority": False, "card": card, "ts": m.ts}
    await bus.publish_json(chat_channel(rid), payload)


_LIVE_STATUSES = frozenset({"running", "queued"})
_RESUMABLE_STATUSES = ("paused", "stopped", "failed")
_STEER_LOST = "The message could not be queued for the run. Please send it again."
_RESUME_LOST = "The run could not be resumed. Please try again."
_OUT_OF_TOKENS = "This run has used its token budget. Start a new run to carry on."


async def _queue_directive(rid: str, text: str, *, attachments: list[dict] | None,
                           priority: bool, playbooks: list[str] | None, message_id: str | None = None) -> bool:
    return await steer.push_steer(rid, text, attachments=attachments or None, priority=priority,
                                  playbooks=playbooks, message_id=message_id)


def _reopen_line(playbooks: list[str]) -> str:
    noun = "playbook" if len(playbooks) == 1 else "playbooks"
    return f"Reopening the run with the {', '.join(playbooks)} {noun}."


async def _answer_chat(rid: str, text: str, *,
                       attachments: list[dict] | None = None,
                       priority: bool = False,
                       playbooks: list[str] | None = None,
                       queued: bool = False,
                       message_id: str | None = None) -> None:
    """Route an operator message by run state. A live run gets the message as a steer and is
    woken so the orchestrator answers through message_operator without losing running commands
    (a priority message interrupts them); a paused run
    keeps the steer for resume; a run that is not live is answered from the orchestrator's
    own saved conversation. Attached playbooks always reopen a finished run, since they only
    mean something when the next executor loads them. `queued` means the send already kept
    the directive; otherwise a directive Redis did not keep is reported and nothing starts.
    Raises when neither a reply was saved nor the run has the message, so it can be answered again."""
    from redcell_core.engine.assistant import answer_run
    handed_over = queued
    try:
        async with session_scope() as s:
            run = await runs_repo.get(s, rid)
        if run is None:
            return
        status = run.status

        async def keep(directive: str) -> bool:
            nonlocal handed_over
            if queued:
                return True
            if await _queue_directive(rid, directive, attachments=attachments,
                                      priority=priority, playbooks=playbooks, message_id=message_id):
                handed_over = True
                return True
            await _post_assistant_line(rid, _STEER_LOST, answers=message_id)
            return False

        if status in _LIVE_STATUSES:
            if await keep(text):
                await bus.publish_json(control_channel(rid), {"action": "interrupt" if priority else "wake"})
            return

        if status == "paused":
            if await keep(text):
                await _post_assistant_line(
                    rid, "The run is paused. I will pick up your message when it resumes.",
                    answers=message_id)
            return

        if playbooks:
            result = {"kind": "continue", "instruction": text, "text": _reopen_line(playbooks)}
        elif queued:
            result = {"kind": "continue", "instruction": text, "text": "Reopening the run to carry that out."}
        else:
            try:
                result = await steer.unless_stopped(rid, {message_id} if message_id else set(),
                                                    lambda: answer_run(rid, text))
            except steer.ReplyStopped:
                await _post_assistant_line(rid, "Stopped.", {"type": "stopped"}, answers=message_id)
                return
        continuing = result.get("kind") == "continue"
        if continuing and runs_repo.over_budget(run.tokens, run.budget_tokens):
            await _post_assistant_line(rid, _OUT_OF_TOKENS, answers=message_id)
            return
        if continuing and not await keep(result.get("instruction") or text):
            return
        await _post_assistant_line(rid, result.get("text") or "(no response)", answers=message_id)
        if continuing:
            async with session_scope() as s:
                transitioned = await runs_repo.start_if_not_running(s, rid)
            if transitioned:
                if await liveness.has_owner(rid):
                    await liveness.mark_restart(rid)
                await queue.enqueue("run_engagement", rid)
            else:
                await bus.publish_json(control_channel(rid), {"action": "interrupt"})
    except Exception:
        get_logger("api.chat").exception("chat answer failed for run %s", rid)
        try:
            await _post_assistant_line(
                rid, "Sorry, I could not process that message. Please try again.", answers=message_id)
        except Exception:
            if not handed_over:
                raise
