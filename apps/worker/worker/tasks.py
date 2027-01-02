"""Worker tasks."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from dataclasses import dataclass

from redcell_core import liveness, steer
from redcell_core.bus import bus, chat_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine.simulator import Simulator
from redcell_core.logs import get_logger
from redcell_core.repositories import runs as runs_repo

_log = get_logger("worker.tasks")

LOST_RUN = "The worker behind this run is gone. It crashed, or the run passed the 24 hour limit."
RETEST_CONCURRENCY = 5
PLANNING_RETRY = 10
RETEST_BROKEN = "Some retests could not finish, see the worker log."
_VERDICT = re.compile(
    r"\b(?P<non>non[-\s\u2010-\u2013]?)?(?P<verdict>reproducible|fixed|inconclusive)\b(?P<asked>\s*\?)?",
    re.I,
)
_NEGATION = re.compile(r"\b(?:not|no|never|neither|nor|cannot|unable|\w+n['\u2019]t)\b", re.I)
_HEDGE = re.compile(
    r"\b(?:whether|unclear|unknown|unsure|uncertain|if|maybe|might|could|perhaps|likely|unlikely|probably|possibly"
    r"|presumably|appears?|seems?"
    r"|(?<!the )(?<!in )(?<!of )(?<!by )(?<!since )(?<!last )may(?!\s+(?:\d|release|update|patch)))\b",
    re.I,
)
_DIRECT_NEGATION = re.compile(
    r"\b(?:not|no|never|neither|nor|cannot|unable|\w+n['\u2019]t)(?:\s+(?:yet|been|be))*\s+$", re.I)
_CANNOT = r"(?:cannot|can not|can['\u2019]?t|could not|couldn['\u2019]?t|unable to|not able to)[ \t]+"
_DISCLAIMER = re.compile(
    r"[ \t]+(?:is|was|remains)[ \t]+(?:not|un\w+)\b"
    r"|[ \t,]+(?:but[ \t]+)?(?:only[ \t]+)?(?:if|unless|assuming|provided)\b"
    r"|[ \t,;:()\u2013\u2014-]*(?:(?:but|though|although|because|since|as|and)[ \t]+)*(?:"
    r"(?:(?:it|this|that|which)[ \t]+)?(?:(?:is|was)[ \t]+)?(?:" + _CANNOT + r"be[ \t]+(?:\w+ly[ \t]+)?"
    r"(?:confirmed|verified|determined|established|proven|sure)"
    r"|not[ \t]+(?:\w+ly[ \t]+)?(?:confirmed|verified|certain|sure)|unconfirmed|unverified)\b"
    r"|(?:i|we)[ \t]+(?:am[ \t]+|are[ \t]+)?(?:" + _CANNOT + r"|not[ \t]+)(?:\w+ly[ \t]+)?"
    r"(?:confirm|verify|determine|establish|claim|prove|conclude|assess|say|tell|be sure|sure|certain)\b"
    r"|" + _CANNOT + r"(?:confirm|verify|determine|establish|prove|say|tell)(?:[ \t]+(?:it|this|that|whether"
    r"|the[ \t]+(?:fix|patch|verdict|result|status|finding|issue|vulnerability))\b|[ \t]*(?:[.,;)]|$)))",
    re.I | re.M,
)
_JSON_LEAD = re.compile(r"\A[\s*_`:]*(?:json\s*(?=\{))?", re.I)
_JSON_VERDICT_KEYS = ("verdict", "status", "result")


def _text_verdict(text: str) -> str:
    cleaned = re.sub(r"[*_`]", "", text)
    unwrapped = re.sub(r"\r?\n(?=[ \t]*[a-z])", " ", cleaned)
    found = _VERDICT.search(unwrapped)
    if found is None or found["non"] or found["asked"]:
        return "inconclusive"
    prefix = unwrapped[:found.start()]
    sentence = re.split(r"[.!?\n]", prefix)[-1]
    if _NEGATION.search(sentence) or _HEDGE.search(sentence) or _DIRECT_NEGATION.search(prefix):
        return "inconclusive"
    if _DISCLAIMER.match(unwrapped, found.end()):
        return "inconclusive"
    return found["verdict"].lower()


def _verdict(reply: str) -> str:
    stripped = reply.strip()
    candidate = _JSON_LEAD.sub("", stripped)
    if not candidate.startswith("{"):
        return _text_verdict(stripped)
    try:
        data, end = json.JSONDecoder().raw_decode(candidate)
    except (ValueError, RecursionError):
        return "inconclusive"
    lowered = {str(k).lower(): v for k, v in data.items()}
    for key in _JSON_VERDICT_KEYS:
        value = lowered.get(key)
        if isinstance(value, str) and (key == "verdict" or _VERDICT.search(re.sub(r"[*_`]", "", value))):
            return _text_verdict(value)
    return _text_verdict(candidate[end:])


@dataclass(frozen=True)
class RetestResult:
    status: str
    problem: str = ""


async def _check_owner_later(redis_client, run_id: str) -> None:
    if redis_client is not None:
        await steer.until_redis_answers(lambda: redis_client.enqueue_job(
            "run_engagement", run_id, True, _defer_by=liveness.TAKEOVER_AFTER))


async def run_engagement(ctx, run_id: str, owner_checked: bool = False) -> None:
    """Run the engagement if no other worker owns it. A job that finds an owner looks once more after that
    lease would have expired, so a dead worker's lease never leaves the run without a job."""
    redis_client = ctx.get("redis") if isinstance(ctx, dict) else None
    claimed = False
    lease_token: str | None = None
    try:
        async with liveness.owning(run_id, redis_client) as lease:
            if lease is None:
                _log.info("run %s already has an owner, skipping this job", run_id)
                if not owner_checked or await liveness.has_restart(run_id, redis_client):
                    await _check_owner_later(redis_client, run_id)
                return
            lease_token = lease.token
            await liveness.clear_restart(run_id, redis_client, except_token=lease_token)
            async with liveness.beating(run_id):
                async with session_scope() as s:
                    claimed = await runs_repo.claim(s, run_id)
                if not claimed:
                    _log.info("run %s is not waiting to start, skipping its job", run_id)
                elif settings.run_mode == "live":
                    from redcell_core.engine.runner import LiveRunner
                    await LiveRunner(bus, run_id, lease=lease).run()
                else:
                    await Simulator(bus).run_one(run_id)
    except liveness.RunOwnershipLost:
        _log.warning("lost ownership of run %s, stopping its job", run_id)
        await _check_owner_later(redis_client, run_id)
        return
    if (
        redis_client is not None
        and lease_token is not None
        and await liveness.take_restart(run_id, lease_token, redis_client)
    ):
        await redis_client.enqueue_job("run_engagement", run_id)
        return
    if claimed:
        await compact_run(ctx, run_id)


async def compact_run(ctx, run_id: str) -> None:
    from redcell_core.engine.run.compaction import compact_idle_run
    try:
        await compact_idle_run(bus, run_id)
    except Exception:
        _log.exception("could not compact the context of run %s", run_id)


async def plan_turn(ctx, run_id: str, again: bool = False) -> None:
    from redcell_core.engine.planning.runner import run_planning_turn
    if not await run_planning_turn(bus, run_id, again=again):
        await ctx["redis"].enqueue_job("plan_turn", run_id, True, _defer_by=PLANNING_RETRY)
        return
    await compact_run(ctx, run_id)


async def resume_running(ctx) -> None:
    async with session_scope() as s:
        running = [r for r in await runs_repo.list_by_status(s, "running") if r.kind != runs_repo.PLANNING]
        seen = {r.id for r in running}
        queued = [
            r for r in await runs_repo.list_by_status(s, "queued")
            if r.kind != runs_repo.PLANNING and r.id not in seen
        ]
    if not running and not queued:
        return
    redis_client = ctx["redis"]
    waiting = await liveness.waiting_for_worker(redis_client)
    for r in [*running, *(q for q in queued if q.id not in waiting)]:
        await redis_client.enqueue_job("run_engagement", r.id)


async def fail_lost_runs(ctx) -> None:
    async with session_scope() as s:
        running = [r.id for r in await runs_repo.list_by_status(s, "running") if r.kind != runs_repo.PLANNING]
    for run_id in await liveness.lost(ctx["redis"], running):
        await _fail_lost_run(ctx["redis"], run_id)


async def watch_for_lost_runs(ctx) -> None:
    while True:
        await asyncio.sleep(liveness.CHECK_EVERY)
        try:
            if await liveness.my_turn_to_check(ctx["redis"]):
                await fail_lost_runs(ctx)
        except Exception:
            _log.exception("could not check for runs without a worker")


async def _fail_lost_run(redis, run_id: str) -> None:
    from redcell_core.repositories import agents as agents_repo
    from redcell_core.repositories import chat as chat_repo
    from redcell_core.repositories import notifications as notifications_repo
    from redcell_core.repositories import sessions as sessions_repo

    async with session_scope() as s:
        if not await runs_repo.change_status(s, run_id, "failed", allowed=("running",)):
            return
        if await liveness.alive(redis, run_id):
            await s.rollback()
            return
        run = await runs_repo.set_failed(s, run_id, LOST_RUN)
        await agents_repo.close_open(s, run_id, "failed")
        msg = await chat_repo.create(s, run_id, "assistant", f"{LOST_RUN} Press Resume to continue it.")
        session = await sessions_repo.get(s, run.session_id)
        await notifications_repo.notify(
            s, kind="run_failed", title="Run failed",
            body=f"{session.name if session else 'A run'} run failed: {LOST_RUN}", link=f"sessions/{run.session_id}")
        payload = {"id": msg.id, "runId": run_id, "role": "assistant", "text": msg.text, "options": None,
                   "ts": msg.ts}
    _log.error("run %s had no worker behind it and was marked as failed", run_id)
    await bus.publish_json(chat_channel(run_id), payload)


async def reindex_embeddings(ctx) -> None:
    from redcell_core.reindex import reindex
    await reindex()


async def operate_shell(ctx, shell_id: str) -> None:
    from redcell_core.engine.opshell import run_operator_shell
    await run_operator_shell(bus, shell_id)


async def generate_report(ctx, report_id: str) -> None:
    from redcell_core.engine.reporting import generate_report as gen
    await gen(report_id)


RETEST_BODY = {
    "reproducible": "The model review marked this reproducible, without contacting the target.",
    "fixed": "The model review marked this fixed, without contacting the target.",
    "inconclusive": "No target check was run, and the retest gave no clear answer. Open the finding for details.",
}


def _retest_prompt(finding, session) -> str:
    from redcell_core.engine.kinds import get_kind

    kind = get_kind(getattr(session, "kind", None))
    details = [f"Session type: {kind.label} ({kind.id})."]
    if kind.id == "code":
        details.append("This finding comes from a source-code review, not a live network target.")
    else:
        article = "an" if kind.label[0].lower() in "aeiou" else "a"
        details.append(f"This finding comes from {article} {kind.label} session, not a source-code review.")
    if getattr(finding, "verification_method", None):
        details.append(f"How it was confirmed: {finding.verification_method}.")
    return (
        f"You previously found this vulnerability: {finding.title} at {finding.location}. "
        f"{' '.join(details)} "
        f"Evidence request: {finding.evidence_request or 'N/A'}. "
        f"Evidence response: {finding.evidence_response or 'N/A'}. "
        "You have no tools and cannot contact the target or read updated files in this check. "
        "Do not guess or claim to have reproduced the issue or verified a fix. "
        "Reply with plain text starting with INCONCLUSIVE, REPRODUCIBLE, or FIXED and a brief explanation, "
        "not JSON. Choose INCONCLUSIVE unless the provided evidence alone determines the answer."
    )


async def _save_retest(finding_id: str, status: str, evidence: str, title: str, body: str,
                       *, announce: bool, problem: str = "") -> RetestResult | None:
    from redcell_core.repositories import findings as findings_repo
    from redcell_core.repositories import notifications as notifications_repo

    async with session_scope() as s:
        finding = await findings_repo.lock(s, finding_id)
        if finding is None:
            return None
        changed = finding.retest_status != status
        await findings_repo.set_retest(s, finding_id, status, evidence)
        if announce and changed:
            await notifications_repo.notify(s, kind="finding", title=notifications_repo.short(title), body=body,
                                            link=notifications_repo.finding_link(finding.session_id, finding_id))
    return RetestResult(status, problem)


async def _retest(finding_id: str, *, announce: bool) -> RetestResult | None:
    from redcell_core.engine.llm import LlmClient, has_usable_credentials, resolve_provider_credentials
    from redcell_core.engine.usage import book_session_call
    from redcell_core.repositories import findings as findings_repo
    from redcell_core.repositories import provider_credentials as creds_repo
    from redcell_core.repositories import sessions as sessions_repo
    from redcell_core.repositories import settings as settings_repo
    from redcell_core.schemas import LlmSettings

    async with session_scope() as s:
        finding = await findings_repo.get(s, finding_id)
        if finding is None:
            _log.warning("retest: finding %s not found", finding_id)
            return None
        session = await sessions_repo.get(s, finding.session_id)
        if session is None:
            _log.warning("retest: session %s not found", finding.session_id)
            return None
        cfg = await settings_repo.get(s)
        base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
        provider = session.provider or base.provider
        model = session.model or base.model
        stored_key, stored_base = await creds_repo.get_secret(s, provider)
        api_key, api_base = resolve_provider_credentials(
            provider, stored_key, stored_base, base, inherit_same_provider_base=True,
        )

    if not has_usable_credentials(provider, api_key, api_base):
        _log.warning("retest: missing usable credentials for provider %s", provider)
        problem = (
            "No custom endpoint configured for custom"
            if provider == "custom"
            else f"No API key configured for {provider}"
        )
        return await _save_retest(finding_id, "inconclusive", problem, f"Retest skipped: {finding.title}",
                                  problem, announce=announce, problem=problem)

    prompt = _retest_prompt(finding, session)

    llm = LlmClient(LlmSettings(provider=provider, model=model, api_key=api_key,
                                 api_base=api_base, reasoning_effort=base.reasoning_effort))
    messages = [{"role": "user", "content": prompt}]
    try:
        out = await llm.complete(messages)
    except Exception as exc:
        _log.exception("retest LLM call failed for %s", finding_id)
        problem = f"LLM call failed: {exc}"
        return await _save_retest(finding_id, "inconclusive", problem, f"Retest failed: {finding.title}",
                                  str(exc)[:200], announce=announce, problem=problem)

    await book_session_call(finding.session_id, out, messages, (provider, model), finding.run_id)
    content = (out.get("content") or "").strip()
    status = _verdict(content)

    return await _save_retest(finding_id, status, content, f"Retest {status}: {finding.title}", RETEST_BODY[status],
                              announce=announce)


async def retest_finding(ctx, finding_id: str) -> None:
    await _retest(finding_id, announce=True)


async def retest_findings(ctx, session_id: str, finding_ids: list[str]) -> None:
    from redcell_core.repositories import notifications as notifications_repo

    slots = asyncio.Semaphore(RETEST_CONCURRENCY)

    async def outcome(finding_id: str) -> tuple[str, str] | None:
        async with slots:
            try:
                result = await _retest(finding_id, announce=False)
            except Exception:
                _log.exception("retest failed for %s", finding_id)
                return "inconclusive", RETEST_BROKEN
        return (result.status, result.problem) if result else None

    outcomes = [o for o in await asyncio.gather(*(outcome(f) for f in finding_ids)) if o]
    if not outcomes:
        return
    counts = Counter(status for status, _ in outcomes)
    labels = (("reproducible", "marked reproducible"),
              ("fixed", "marked fixed"), ("inconclusive", "inconclusive"))
    summary = ", ".join(f"{counts[status]} {label}" for status, label in labels if counts[status])
    body = f"{summary} (target not contacted)"
    problem = next((p for _, p in outcomes if p), "")
    if problem:
        body = f"{body}. {problem[:200]}"
    total = len(outcomes)
    async with session_scope() as s:
        await notifications_repo.notify(s, kind="finding",
                                        title=f"Retest finished: {total} finding{'' if total == 1 else 's'}",
                                        body=body, link=f"findings?session={session_id}")
