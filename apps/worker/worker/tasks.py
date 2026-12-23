"""Worker tasks."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from dataclasses import dataclass

from redcell_core.bus import bus
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine.simulator import Simulator
from redcell_core.logs import get_logger
from redcell_core.repositories import runs as runs_repo

_log = get_logger("worker.tasks")

RETEST_CONCURRENCY = 5
RETEST_BROKEN = "Some retests could not finish, see the worker log."
_VERDICT = re.compile(
    r"\b(?P<negated>(?:not|no\s+longer|cannot|\w+n['\u2019]t)\s+(?:\w+\s+){0,2}|non[- ]?)?"
    r"(?P<verdict>reproducible|fixed|inconclusive)\b", re.I)


def _verdict(reply: str) -> str:
    found = _VERDICT.search(re.sub(r"[*_`]", "", reply))
    if found is None or found["negated"]:
        return "inconclusive"
    return found["verdict"].lower()


@dataclass(frozen=True)
class RetestResult:
    session_id: str
    before: str | None
    status: str
    title: str
    body: str
    problem: str = ""


async def run_engagement(ctx, run_id: str) -> None:
    async with session_scope() as s:
        run = await runs_repo.get(s, run_id)
        if run is None or run.kind == runs_repo.PLANNING:
            return
        await runs_repo.set_status(s, run_id, "running")
    if settings.run_mode == "live":
        from redcell_core.engine.runner import LiveRunner  # lazy: pulls litellm/langgraph
        await LiveRunner(bus, run_id).run()
    else:
        await Simulator(bus).run_one(run_id)


async def plan_turn(ctx, run_id: str) -> None:
    from redcell_core.engine.planning.runner import run_planning_turn
    await run_planning_turn(bus, run_id)


async def resume_running(ctx) -> None:
    async with session_scope() as s:
        running = await runs_repo.list_by_status(s, "running")
    for r in running:
        await ctx["redis"].enqueue_job("run_engagement", r.id)


async def operate_shell(ctx, shell_id: str) -> None:
    from redcell_core.engine.opshell import run_operator_shell
    await run_operator_shell(bus, shell_id)


async def generate_report(ctx, report_id: str) -> None:
    from redcell_core.engine.reporting import generate_report as gen
    await gen(report_id)


async def _retest(finding_id: str) -> RetestResult | None:
    from redcell_core.engine.llm import LlmClient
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
        before = finding.retest_status
        cfg = await settings_repo.get(s)
        base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
        provider = session.provider or base.provider
        model = session.model or base.model
        api_key, api_base = await creds_repo.get_secret(s, provider)
        if not api_key and provider == base.provider:
            api_key, api_base = base.api_key, base.api_base

    if not api_key:
        _log.warning("retest: no API key for provider %s", provider)
        async with session_scope() as s:
            problem = f"No API key configured for {provider}"
            await findings_repo.set_retest(s, finding_id, "inconclusive", problem)
        return RetestResult(finding.session_id, before, "inconclusive", f"Retest skipped: {finding.title}",
                            f"No API key for {provider}", problem)

    prompt = (
        f"You previously found this vulnerability: {finding.title} at {finding.location}. "
        f"Evidence request: {finding.evidence_request or 'N/A'}. "
        f"Evidence response: {finding.evidence_response or 'N/A'}. "
        "Reproduce it and confirm if it is still present. "
        "Reply with REPRODUCIBLE, FIXED, or INCONCLUSIVE and a brief explanation."
    )

    llm = LlmClient(LlmSettings(provider=provider, model=model, api_key=api_key,
                                 api_base=api_base or base.api_base, reasoning_effort=base.reasoning_effort))
    try:
        out = await llm.complete([{"role": "user", "content": prompt}])
    except Exception as exc:
        _log.exception("retest LLM call failed for %s", finding_id)
        async with session_scope() as s:
            problem = f"LLM call failed: {exc}"
            await findings_repo.set_retest(s, finding_id, "inconclusive", problem)
        return RetestResult(finding.session_id, before, "inconclusive", f"Retest failed: {finding.title}",
                            str(exc)[:200], problem)

    content = (out.get("content") or "").strip()
    status = _verdict(content)

    async with session_scope() as s:
        await findings_repo.set_retest(s, finding_id, status, content)
    return RetestResult(finding.session_id, before, status, f"Retest: {finding.title} is {status}", content[:300])


async def retest_finding(ctx, finding_id: str) -> None:
    from redcell_core.repositories import notifications as notifications_repo

    result = await _retest(finding_id)
    if result is None or result.status == result.before:
        return
    async with session_scope() as s:
        await notifications_repo.notify(s, kind="finding", title=result.title, body=result.body,
                                        link=f"sessions/{result.session_id}")


async def retest_findings(ctx, session_id: str, finding_ids: list[str]) -> None:
    from redcell_core.repositories import notifications as notifications_repo

    slots = asyncio.Semaphore(RETEST_CONCURRENCY)

    async def outcome(finding_id: str) -> tuple[str, str] | None:
        async with slots:
            try:
                result = await _retest(finding_id)
            except Exception:
                _log.exception("retest failed for %s", finding_id)
                return "inconclusive", RETEST_BROKEN
        return (result.status, result.problem) if result else None

    outcomes = [o for o in await asyncio.gather(*(outcome(f) for f in finding_ids)) if o]
    if not outcomes:
        return
    counts = Counter(status for status, _ in outcomes)
    labels = (("reproducible", "still reproduces" if counts["reproducible"] == 1 else "still reproduce"),
              ("fixed", "fixed"), ("inconclusive", "inconclusive"))
    body = ", ".join(f"{counts[status]} {label}" for status, label in labels if counts[status])
    problem = next((p for _, p in outcomes if p), "")
    if problem:
        body = f"{body}. {problem[:200]}"
    total = len(outcomes)
    async with session_scope() as s:
        await notifications_repo.notify(s, kind="finding",
                                        title=f"Retest finished: {total} finding{'' if total == 1 else 's'}",
                                        body=body, link=f"sessions/{session_id}")
