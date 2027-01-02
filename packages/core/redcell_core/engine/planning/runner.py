"""One planning turn: read what the operator said or changed, let the planner answer with its
restricted tools, and keep the conversation for the next turn and for the run that follows."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import select

from ... import steer
from ...bus import Bus, chat_channel
from ...chat_feed import publish_message
from ...config import settings
from ...db import session_scope
from ...logs import get_logger
from ...models import Run
from ...repositories import agents as agents_repo
from ...repositories import chat as chat_repo
from ...repositories import chat_queue
from ...repositories import files as files_repo
from ...repositories import proxies as proxies_repo
from ...repositories import runs as runs_repo
from ...repositories import servers as servers_repo
from ...repositories import sessions as sessions_repo
from ...repositories import settings as settings_repo
from ...repositories.provider_credentials import UnreadableCredentialError
from ...schemas import ExecutionSettings, LlmSettings
from .. import context_window, media
from ..execution import build_backend
from ..llm import has_usable_credentials
from ..provider_errors import describe_provider_error
from ..run.compaction import MANUAL
from ..run.support import bad_call_result, not_run_result, parse_tool_args, proxy_url_with_creds
from ..runner import LiveRunner, missing_infra
from ..vpn import VpnError
from . import gate, prompt
from . import settings as draft
from .heuristics import enrich_proposal

_log = get_logger("engine.planning")

MAX_STEPS = 8
STOPPED_NOTE = ("[REDCELL] The operator stopped your reply here. Do not continue it on your own. Wait for what the "
                "operator says next.")
TRANSCRIPT_KEEP = 48
TOOL_RESULT_KEEP = 3000
PLANNING_STATUS = "planning"
_NOT_STARTED = object()
_LLM_ARGS = {"additional_hosts": "servers"}


def _llm_args_to_fields(args: dict[str, Any]) -> dict[str, Any]:
    return {_LLM_ARGS.get(k, k): v for k, v in args.items()}


def _trim_transcript(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = []
    for m in messages:
        if m.get("role") == "tool":
            m = {**m, "content": str(m.get("content") or "")[:TOOL_RESULT_KEEP]}
        kept.append(m)
    if len(kept) <= TRANSCRIPT_KEEP:
        return kept
    notes = [m for m in kept[:-TRANSCRIPT_KEEP] if context_window.is_context_message(m)]
    tail = kept[-TRANSCRIPT_KEEP:]
    while tail and tail[0].get("role") != "user":
        tail = tail[1:]
    return [*notes, *tail]


def _edit_line(before: dict[str, Any], after: dict[str, Any], keys: list[str]) -> str:
    def show(v: Any) -> str:
        if isinstance(v, list):
            return ", ".join(x if isinstance(x, str) else f"{x.get('server_id')} as {x.get('role')}" for x in v) or "none"
        return str(v) if v not in (None, "") else "empty"
    changes = "; ".join(f"{k}: {show(after.get(k))} (was {show(before.get(k))})" for k in keys)
    return f"[Operator changed the settings] {changes}"


def _unreadable_key_message(exc: InvalidToken) -> str:
    if isinstance(exc, UnreadableCredentialError):
        return (
            f"The saved key for {exc.provider_id} can no longer be read. "
            "Enter it again in Settings, or pick another model in Session settings, then press Try again."
        )
    return (
        "The saved login of a server, proxy or VPN in this session can no longer be read. "
        "Save it again on the Servers, Proxies or VPN page, or pick another one in Session settings, "
        "then press Try again."
    )


async def _post_planning_error(bus: Bus, run_id: str, text: str) -> None:
    async with session_scope() as s:
        run = await runs_repo.get(s, run_id)
        if run is None or run.kind != runs_repo.PLANNING or run.status != PLANNING_STATUS:
            return
        msg = await chat_repo.create(s, run_id, "assistant", text, card={"type": "retry"})
        payload = {
            "id": msg.id,
            "runId": run_id,
            "role": "assistant",
            "text": text,
            "options": None,
            "attachments": None,
            "priority": False,
            "card": {"type": "retry"},
            "ts": msg.ts,
        }
    await bus.publish_json(chat_channel(run_id), payload)


class PlanningRunner(LiveRunner):
    """The orchestrator in its planning state: same model, planning prompt, planning tools only."""

    def __init__(self, bus: Bus, run_id: str) -> None:
        super().__init__(bus, run_id)
        self._probe_ready = False
        self._probe_error: str | None = None
        self._state: dict[str, Any] = {}
        self._snap: dict[str, Any] = {}
        self._unseen_fields: set[str] = set()
        self._unseen_edits: list[str] = []
        self._named = gate.Named()
        self._named_exclusions: list[str] = []
        self._operator_texts: list[str] = []
        self._fresh_texts: list[str] = []
        self._budget = gate.Budget()
        self._catalog = draft.Catalog()
        self._files: list[str] = []
        self._answering: set[str] = set()
        self._progress: list[dict[str, Any]] = []

    async def _ensure_orchestrator(self, s) -> str:
        agent = await agents_repo.root(s, self.run_id)
        if agent is None:
            agent = await agents_repo.add(s, {"run_id": self.run_id, "name": "planner", "role": "root",
                                              "status": "idle", "action": "planning the run", "calls": 0})
        self._main_meter = context_window.AgentMeter(name="planner", role="planner")
        return agent.id

    async def _set_agent(self, status: str) -> None:
        async with session_scope() as s:
            await agents_repo.update(s, self.orch_id, status=status)

    async def _book_usage(self, out: dict[str, Any], source: str) -> None:
        await super()._book_usage(out, source)
        self._budget.cost_used += float(out.get("cost") or 0.0)

    async def _still_planning(self) -> bool:
        async with session_scope() as s:
            session = await sessions_repo.get(s, self.session_id)
            run = await runs_repo.get(s, self.run_id)
        return bool(session and run and session.status == PLANNING_STATUS and run.status == PLANNING_STATUS)

    async def _post(self, text: str, card: dict[str, Any] | None = None) -> str:
        async with session_scope() as s:
            msg = await chat_repo.create(s, self.run_id, "assistant", text, card=card)
            payload = {"id": msg.id, "runId": self.run_id, "role": "assistant", "text": text,
                       "options": None, "attachments": None, "priority": False, "card": card, "ts": msg.ts}
        await self.bus.publish_json(chat_channel(self.run_id), payload)
        return payload["id"]

    async def _message_operator(self, text: str) -> dict:
        text = (text or "").strip()
        if text:
            await self._post(text)
        return {"sent": bool(text)}

    async def _sync_model(self) -> bool:
        async with session_scope() as s:
            run = await runs_repo.get(s, self.run_id)
            if run is None or run.kind != runs_repo.PLANNING:
                return False
            session = await sessions_repo.get(s, run.session_id)
            if session is None or session.status != PLANNING_STATUS or run.status != PLANNING_STATUS:
                return False
            cfg = await settings_repo.get(s)
            base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
            run.provider = session.provider or base.provider
            run.model = session.model or base.model
        return True

    async def turn(self) -> None:
        if not await self._sync_model():
            return
        self.backend = _NOT_STARTED
        try:
            await self._load()
        except InvalidToken as exc:
            if not await self._has_new_input():
                return
            _log.warning("planning turn could not read stored credentials for run %s", self.run_id)
            await _post_planning_error(self.bus, self.run_id, _unreadable_key_message(exc))
            return
        self.backend = None
        self._browser = None
        await self._set_agent("running")
        answered = False
        try:
            try:
                answered = await self._turn()
            except steer.ReplyStopped:
                answered = await self._end_stopped()
        finally:
            try:
                await self._set_agent("idle")
            except Exception:
                _log.warning("could not mark the planner idle for run %s", self.run_id)
            await self._close_probe()
        if answered:
            await self._deliver_next()

    async def _unless_stopped[T](self, work: Callable[[], Awaitable[T]]) -> T:
        return await steer.unless_stopped(self.run_id, self._answering, work)

    async def _check_stopped(self) -> None:
        if await steer.reply_stopped(self.run_id, self._answering):
            raise steer.ReplyStopped(self.run_id)

    async def _end_stopped(self) -> bool:
        if self.backend is not None:
            self._probe_ready = True
        seen = set(self._state.get("seen") or []) | self._answering
        await self._save([*self._progress, {"role": "user", "content": STOPPED_NOTE}], seen)
        await self._post("Stopped.", {"type": "stopped"})
        return True

    async def _deliver_next(self) -> None:
        """Put the next queued message in the chat and ask for the turn that answers it."""
        if not await self._still_planning():
            return
        async with session_scope() as s:
            status = await s.scalar(select(Run.status).where(Run.id == self.run_id).with_for_update())
            msg = await chat_queue.deliver_next(s, self.run_id) if status == PLANNING_STATUS else None
        if msg is None:
            return
        await steer.mark_planning_dirty(self.run_id)
        try:
            await publish_message(self.bus, msg)
        except Exception:
            _log.warning("could not show a queued message in run %s", self.run_id, exc_info=True)

    async def _has_new_input(self) -> bool:
        async with session_scope() as s:
            run = await runs_repo.get(s, self.run_id)
            state = dict(run.planner or {})
            seen = set(state.get("seen") or [])
            if any(m.role == "operator" and m.id not in seen for m in await chat_repo.list_for_run(s, self.run_id)):
                return True
            if await chat_queue.waiting(s, self.run_id):
                return True
            before = state.get("snapshot")
            if not before:
                return False
            session = await sessions_repo.get(s, self.session_id)
            return bool(draft.changed_fields(before, await draft.snapshot(s, session)))

    async def compact_saved(self) -> bool:
        self._opens_run = False
        self.backend = _NOT_STARTED
        await self._load()
        self.backend = self._browser = None
        asked = await steer.take_compact(self.run_id)
        if asked is None:
            return False
        await self._read()
        shorter = await self._compact(list(self._state.get("messages") or []), prompt.TOOLS,
                                      (self._preamble(), []), MANUAL, asked.get("focus") or None)
        if shorter is None:
            return False
        async with session_scope() as s:
            await runs_repo.merge_planner(s, self.run_id, {"messages": shorter})
        return True

    async def _close_probe(self) -> None:
        try:
            await self._disconnect_vpn("planning paused until the next message")
        except Exception:
            pass
        if self.backend is not None and self._probe_ready:
            try:
                await self.backend.close()
            except Exception:
                _log.warning("could not remove the planning container for run %s", self.run_id)

    async def _read(self) -> tuple[list, dict[str, Any]]:
        async with session_scope() as s:
            run = await runs_repo.get(s, self.run_id)
            session = await sessions_repo.get(s, self.session_id)
            self._state = dict(run.planner or {})
            self._snap = await draft.snapshot(s, session)
            self._catalog = await draft.load_catalog(s)
            history = await chat_repo.list_for_run(s, self.run_id)
            self._budget = gate.Budget(calls_used=int(self._state.get("calls") or 0),
                                       calls_cap=settings.planning_footprint_calls,
                                       cost_used=float(run.cost_usd or 0.0),
                                       cost_cap=settings.planning_cost_cap_usd)
            files = await files_repo.list_for_session(s, self.session_id, kind="assessment")
        self._files = [f.filename for f in files]
        return history, dict(self._state.get("snapshot") or {})

    async def _turn(self) -> bool:
        """True when every message in the chat has been answered, so the next queued one can follow."""
        history, before = await self._read()
        seen = set(self._state.get("seen") or [])
        fresh = [m for m in history if m.role == "operator" and m.id not in seen]
        self._operator_texts = [m.text for m in history if m.role == "operator"]
        self._fresh_texts = [m.text for m in fresh]
        self._rebuild_named()
        edited = draft.changed_fields(before or None, self._snap) if before else []
        if not fresh and not edited:
            return True
        if fresh:
            async with session_scope() as s:
                await runs_repo.drop_planner_key(s, self.run_id, "confirm")
            self._state.pop("confirm", None)
        previous = list(self._state.get("messages") or [])
        self._answering = {m.id for m in fresh}
        self._progress = [*previous, *({"role": "user", "content": f"[Operator] {m.text}".rstrip()} for m in fresh)]
        new_input: list[dict[str, Any]] = []
        if edited:
            new_input.append({"role": "user", "content": _edit_line(before, self._snap, edited)})
        for m in fresh:
            line = f"[Operator] {m.text}".rstrip()
            if prompt.is_confirmation(m.text):
                line += "\n" + prompt.NOT_STARTED_NOTE
            prepared = await self._unless_stopped(
                partial(self._read_operator_attachments, m.attachments, m.id, stage=False))
            new_input.append(media.message(line, prepared))
        transcript = previous + new_input
        self._progress = transcript
        await self._check_stopped()
        try:
            if settings.run_mode != "live":
                transcript = await self._simulated(transcript, fresh)
            elif not self._has_key():
                reason = (
                    "No custom endpoint is set for custom."
                    if self.llm.cfg.provider == "custom"
                    else f"No API key is set for {self.llm.cfg.provider}."
                )
                await self._post_failure(reason)
                await self._save(previous, seen)
                return False
            else:
                transcript = await self._converse(transcript)
        except steer.ReplyStopped:
            raise
        except Exception as exc:
            info = describe_provider_error(exc, secrets=self._llm_secrets())
            await self._event("planner", "steer", info.activity_line() if info.from_provider else f"planner error: {exc}")
            await self._post_failure(f"The model {self.llm.cfg.provider}/{self.llm.cfg.model} failed: "
                                     f"{info.summary() if info.from_provider else exc}"[:600])
            await self._save(previous, seen)
            return False
        seen.update(m.id for m in fresh)
        await self._save(transcript, seen)
        return True

    async def _post_failure(self, reason: str) -> None:
        reason = reason.strip().rstrip(".") + "."
        await self._post(f"{reason} Pick another model in Session settings, then press Try again to send your "
                         "message again.", {"type": "retry"})

    async def _refresh_files(self) -> None:
        try:
            async with session_scope() as s:
                files = await files_repo.list_for_session(s, self.session_id, kind="assessment")
        except Exception:
            return
        self._files = [f.filename for f in files]

    def _has_key(self) -> bool:
        return any(
            has_usable_credentials(client.cfg.provider, client.cfg.api_key, client.cfg.api_base)
            for client in (self.llm, *self.llm.fallbacks)
        )

    async def _save(self, transcript: list[dict[str, Any]], seen: set[str]) -> None:
        patch = {"messages": _trim_transcript(transcript), "seen": sorted(seen),
                 "named": self._named.to_json(), "snapshot": self._snap, "calls": self._budget.calls_used}
        if self._state.get("budget_note"):
            patch["budget_note"] = True
        async with session_scope() as s:
            await runs_repo.merge_planner(s, self.run_id, patch)

    def _rebuild_named(self, exclusions: list[str] | None = None) -> None:
        named = gate.Named()
        self._named_exclusions = list(self._snap.get("exclusions") or []) if exclusions is None else exclusions
        named.exclude_values(self._named_exclusions)
        for key in ("roe", "brief"):
            named.exclude_text(str(self._snap.get(key) or ""))
        for text in self._operator_texts:
            named.exclude_text(text)
        for key in ("scope", "targets", "source"):
            value = self._snap.get(key)
            named.add_values(value if isinstance(value, list) else [value])
        for text in self._fresh_texts:
            named.add_text(text)
        self._named = named

    def _preamble(self) -> list[dict[str, Any]]:
        problems = draft.start_problems(self._snap, self._catalog, has_app_file=bool(self._files))
        ctx = prompt.context(self._snap, self._catalog, self._named, self._budget, files=self._files,
                             confirm_pending=bool(self._state.get("confirm")), start_problems=problems)
        return [{"role": "system", "content": prompt.SYSTEM},
                {"role": "system", "content": self._untrusted_directive()},
                {"role": "system", "content": ctx}]

    async def _converse(self, transcript: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for step in range(MAX_STEPS + 1):
            self._progress = transcript
            if not await self._still_planning():
                return transcript
            last = step == MAX_STEPS
            await self._refresh_files()
            out, transcript = await self._unless_stopped(partial(
                self._complete_in_context, transcript, None if last else prompt.TOOLS, source="planner",
                before=self._preamble()))
            calls = [] if last else (out.get("tool_calls") or [])
            text = str(out.get("content") or "").strip()
            transcript = transcript + [self._assistant_msg({**out, "tool_calls": calls})]
            if text and await self._still_planning():
                await self._post(text)
            if not calls:
                return transcript
            self._unseen_fields, self._unseen_edits = set(), []
            for call in calls:
                await self._check_stopped()
                name = call["name"]
                args, problem = parse_tool_args(call["arguments"])
                try:
                    result = not_run_result(name, problem) if problem else await self.dispatch(name, args)
                except steer.ReplyStopped:
                    raise
                except Exception as exc:
                    result = bad_call_result(name, exc)
                    if result is None:
                        raise
                    _log.warning("%s failed in run %s", name, self.run_id, exc_info=True)
                if name == "propose_settings" and self._unseen_edits and isinstance(result, dict):
                    result = {**result, "operator_edit": "; ".join(self._unseen_edits)}
                content = gate.result_text(result)
                if name in gate.FOOTPRINT_TOOLS and not problem and not result.get("blocked"):
                    content = self._wrap_untrusted(content)
                transcript = transcript + [{"role": "tool", "tool_call_id": call["id"], "name": name,
                                            "content": content}]
        return transcript

    async def _refresh_exclusions(self) -> None:
        if not self.session_id:
            return
        async with session_scope() as s:
            session = await sessions_repo.get(s, self.session_id)
        if session is None:
            return
        latest = list(getattr(session, "exclusions", None) or [])
        if latest != self._named_exclusions:
            self._rebuild_named(latest)

    async def _probe_excluded(self, target: str) -> str | None:
        await self._refresh_exclusions()
        if not self._named.excludes(target):
            return None
        return f"{target} is excluded now, so the lookup was not run."

    async def dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "propose_settings":
            return await self._propose(_llm_args_to_fields(args))
        if name == "request_start":
            return await self._request_start(str(args.get("summary") or ""))
        await self._refresh_exclusions()
        verdict = gate.check(name, args if isinstance(args, dict) else {}, self._named, self._budget)
        if isinstance(verdict, dict):
            await self._event("planner", "steer", f"blocked while planning: {name}: {verdict['error'][:160]}")
            if self._budget.exhausted() and not self._state.get("budget_note"):
                self._state["budget_note"] = True
                await self._post(self._budget_line())
            return verdict
        return await self._unless_stopped(lambda: self._probe(verdict))

    def _budget_line(self) -> str:
        return (f"I have used the footprinting budget for planning ({self._budget.calls_used} lookups). I will "
                "plan with what I have; the run can go further once you start it.")

    async def _probe(self, probe: gate.Probe) -> dict[str, Any]:
        problem = await self._ready_probe()
        if problem:
            return {"error": problem}
        await self._governor_acquire(probe.target, "planner")
        await self._event("planner", "tool", f"{probe.tool} {probe.target}")
        res = await self._exec(probe.command, guard=lambda: self._probe_excluded(probe.target))
        self._budget.calls_used += 1
        output = getattr(res, "output", "") or ""
        if output.startswith("[REDCELL]"):
            return {"error": output[:400]}
        result = probe.parse(output)
        await self._event("planner", "net", f"{probe.tool} {probe.target}: {gate.result_text(result)[:200]}")
        return result

    async def _ready_probe(self) -> str | None:
        if self._probe_error:
            return self._probe_error
        if self._probe_ready:
            return None
        try:
            self.backend = await self._probe_backend()
            await self.backend.start(on_status=self._status)
            self._probe_ready = True
            await self._connect_vpn()
        except VpnError as exc:
            self._probe_error = f"The VPN did not connect, so no lookups can run: {exc}"
        except Exception as exc:
            self._probe_error = f"The execution environment did not start, so no lookups can run: {exc}"
        return self._probe_error

    async def _probe_backend(self):
        server = secret = proxy_url = None
        async with session_scope() as s:
            session = await sessions_repo.get(s, self.session_id)
            cfg = await settings_repo.get(s)
            exec_cfg = ExecutionSettings(**cfg.execution) if cfg.execution else ExecutionSettings()
            if session.server_id:
                server = await servers_repo.get(s, session.server_id)
                if server is None:
                    raise RuntimeError(missing_infra("server"))
                secret = await servers_repo.get_secret(s, session.server_id)
            if session.proxy_id:
                proxy = await proxies_repo.get(s, session.proxy_id)
                if proxy is None:
                    raise RuntimeError(missing_infra("proxy"))
                proxy_url = proxy_url_with_creds(proxy, await proxies_repo.get_secret(s, session.proxy_id))
            self._vpn_spec = self._vpn_missing = None
            await self._load_vpn(s, session, proxy_url)
        vpn_kind = self._vpn_spec.kind if self._vpn_spec else None
        return build_backend(exec_cfg, server=server, server_secret=secret, proxy_url=proxy_url,
                             name=f"redcell-plan-{self.session_id[:12]}", vpn=vpn_kind)

    async def _propose(self, fields: dict[str, Any]) -> dict[str, Any]:
        if not await self._still_planning():
            return {"error": "The run has started; settings are no longer planned here."}
        async with session_scope() as s:
            self._catalog = await draft.load_catalog(s)
            session = await sessions_repo.get(s, self.session_id)
            current = await draft.snapshot(s, session)
            unseen = draft.changed_fields(self._snap, current)
            operator_edit = _edit_line(self._snap, current, unseen) if unseen else ""
            if unseen:
                self._snap = current
                self._rebuild_named()
                self._unseen_fields.update(unseen)
                self._unseen_edits.append(operator_edit)
            overwritten = {"ok": False, "errors": list(self._unseen_edits),
                           "note": "Nothing was applied. Propose again on top of the operator's values."}
            if self._unseen_fields.intersection(fields):
                return overwritten
            clean, errors = draft.validate(fields, current, self._catalog)
            errors = draft.placeholder_errors(fields) + errors
            unreachable = await draft.endpoint_error(clean, current, self._catalog)
            if unreachable:
                errors.append(unreachable)
            if errors:
                refused: dict[str, Any] = {"ok": False, "errors": errors,
                                           "note": "Nothing was applied. Fix these and call again."}
                if operator_edit:
                    refused["operator_edit"] = operator_edit
                return refused
            if self._unseen_fields.intersection(clean):
                return overwritten
            await draft.apply(s, self.session_id, clean)
            await s.flush()
            session = await sessions_repo.get(s, self.session_id)
            after = await draft.snapshot(s, session)
        previous_card = self._state.get("card_snapshot")
        changed = draft.changed_fields(previous_card, after) if previous_card else []
        operator_view = draft.changed_fields(current, after)
        self._snap = after
        if not self._probe_ready:
            self._probe_error = None
        self._rebuild_named()
        if previous_card is not None and not draft.changed_fields(previous_card, after):
            return {"ok": True, "changed": [], "note": "Nothing changed, so no new card was shown."}
        card = {"type": "settings", "values": draft.camel_values(after),
                "changed": [draft.CAMEL.get(k, k) for k in changed]}
        await self._post("", card)
        self._state["card_snapshot"] = after
        async with session_scope() as s:
            await runs_repo.merge_planner(s, self.run_id, {"card_snapshot": after, "snapshot": after})
        out: dict[str, Any] = {"ok": True, "changed": operator_view or list(clean), "card_shown": True}
        if operator_edit:
            out["operator_edit"] = operator_edit
        await self._refresh_files()
        problems = draft.start_problems(after, self._catalog, has_app_file=bool(self._files))
        if problems:
            out["start_blockers"] = problems
            out["note"] = ("The run cannot start until these are fixed. Do not offer to start yet; fill them in "
                           "or ask the operator.")
        return out

    async def _request_start(self, summary: str) -> dict[str, Any]:
        if not await self._still_planning():
            return {"error": "The run has already started."}
        async with session_scope() as s:
            catalog = await draft.load_catalog(s)
            session = await sessions_repo.get(s, self.session_id)
            snap = await draft.snapshot(s, session)
            problems = draft.start_problems(snap, catalog, has_app_file=await draft.has_app_file(s, self.session_id))
        if problems:
            return {"ok": False, "problems": problems,
                    "note": "The run cannot start yet. Fix these with propose_settings or ask the operator."}
        summary = re.sub(r"\s+", " ", summary).strip()[:600]
        provider, model = (snap["provider"], snap["model"]) if snap["model"] else catalog.default_model
        shown = f"{summary} Model: {provider}/{model}.".strip()
        card = {"type": "start", "summary": shown, "values": draft.camel_values(snap)}
        message_id = await self._post("", card)
        async with session_scope() as s:
            await runs_repo.merge_planner(s, self.run_id, {"confirm": {"messageId": message_id},
                                                            "start_summary": summary})
        self._state["confirm"] = {"messageId": message_id}
        return {"ok": True, "note": ("A confirmation card is shown to the operator. The run starts only when they "
                                     "confirm it. Do not say it has started.")}

    async def _simulated(self, transcript: list[dict[str, Any]], fresh: list) -> list[dict[str, Any]]:
        text = "\n".join(m.text for m in fresh)
        if fresh and prompt.is_confirmation(text):
            result = await self._request_start("Simulated run with the current settings.")
            if result.get("ok"):
                return transcript
            await self._post("The run cannot start yet: " + " ".join(result.get("problems") or []))
            return transcript
        proposal = enrich_proposal(None, text) if text.strip() else None
        fields: dict[str, Any] = {}
        if proposal is not None:
            for key in ("name", "client", "kind", "source", "scope", "targets", "roe", "brief"):
                value = getattr(proposal, key)
                if value not in (None, [], ""):
                    fields[key] = value
        if fields:
            result = await self._propose(fields)
            if result.get("errors"):
                await self._post("I could not use that: " + " ".join(result["errors"]))
                return transcript
            await self._post("I drafted the settings from your message. Change anything in the card, or start "
                             "the run when it looks right.")
        else:
            await self._post("Tell me the target, a URL, host, IP or repository, and I will draft the settings.")
        return transcript


async def run_planning_turn(bus: Bus, run_id: str, *, again: bool = False) -> bool:
    """Run planning turns for a session until no operator input is waiting. Concurrent jobs for the
    same run hand their work to the one holding the lock instead of answering twice. False when the lock
    was held, so the caller has to come back with `again` in case that holder died."""
    if not await steer.mark_planning_dirty(run_id, only_if_marked=again):
        return True
    token = await steer.acquire_planning(run_id)
    if token is None:
        return False
    lost = False
    try:
        async with steer.keeping_planning(run_id, token):
            while True:
                await steer.clear_planning_dirty(run_id)
                try:
                    await PlanningRunner(bus, run_id).turn()
                except Exception as exc:
                    _log.exception("planning turn failed for run %s", run_id)
                    text = (
                        _unreadable_key_message(exc)
                        if isinstance(exc, InvalidToken)
                        else "The planning turn failed before it finished. Press Try again to send your message again."
                    )
                    try:
                        await _post_planning_error(bus, run_id, text)
                    except Exception:
                        _log.warning("could not post planning turn failure to chat for run %s", run_id)
                if not await steer.planning_dirty(run_id):
                    break
    except steer.PlanningLockLost:
        _log.warning("a planning turn lost its lock and was stopped for run %s", run_id)
        lost = True
    finally:
        await steer.release_planning(run_id, token)
    if lost or await steer.planning_dirty(run_id):
        return await run_planning_turn(bus, run_id)
    return True


async def compact_planning(bus: Bus, run_id: str) -> None:
    """Compact the planning chat now. A turn that is already running takes the request itself."""
    token = await steer.acquire_planning(run_id)
    if token is None:
        return
    try:
        async with steer.keeping_planning(run_id, token):
            await PlanningRunner(bus, run_id).compact_saved()
    finally:
        await steer.release_planning(run_id, token)
    if await steer.planning_dirty(run_id):
        await run_planning_turn(bus, run_id)
