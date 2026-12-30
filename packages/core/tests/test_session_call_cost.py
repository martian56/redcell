"""Model calls made outside a run are booked on one of the session's runs (issue #590)."""

import json

import pytest
from redcell_core.db import session_scope
from redcell_core.engine import usage
from redcell_core.engine.reporting.narrative import write_narrative
from redcell_core.models import Run, Session
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.schemas import LlmSettings
from sqlalchemy import delete

USED = {"usage_tokens": 120, "input_tokens": 100, "output_tokens": 20, "cost": 0.25}


class ReportLLM:
    cfg = LlmSettings(provider="moonshot", model="kimi-k3")

    def __init__(self, answer):
        self.answer = answer

    async def complete(self, messages, tools=None, tool_choice="auto"):
        if isinstance(self.answer, Exception):
            raise self.answer
        return dict(self.answer)


@pytest.fixture
async def session():
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Cost", "client": "C", "scope": [], "targets": []})
    yield ses
    async with session_scope() as s:
        await s.execute(delete(Run).where(Run.session_id == ses.id))
        await s.execute(delete(Session).where(Session.id == ses.id))


async def _run(sid, day, kind="engagement"):
    async with session_scope() as s:
        row = await runs_repo.create(s, {"session_id": sid, "name": "r", "status": "completed", "model": "m",
                                         "kind": kind, "started_at": f"2026-12-{day:02}T00:00:00Z"})
        return row.id


async def _booked(rid):
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        return run.tokens, run.input_tokens, run.output_tokens, run.cost_usd


async def test_calls_far_below_a_cent_still_add_up(session):
    rid = await _run(session.id, 1)
    for _ in range(10):
        async with session_scope() as s:
            await runs_repo.set_meters(s, rid, 1, 0.00001, 0)
    assert (await _booked(rid))[3] == pytest.approx(0.0001)


@pytest.mark.parametrize(("content", "booked"), [
    (json.dumps({"executive_summary": "Tested."}), (120, 100, 20, 0.25)),
    ("not json", (240, 200, 40, 0.5)),
    ("", (240, 200, 40, 0.5)),
])
async def test_every_report_call_is_booked_including_the_retry_after_bad_output(session, content, booked):
    rid = await _run(session.id, 1)
    out = await write_narrative(ReportLLM({"content": content, **USED}), session, [], [], [])
    assert out["executive_summary"]
    assert await _booked(rid) == booked


async def test_a_failed_report_call_books_nothing(session):
    rid = await _run(session.id, 1)
    out = await write_narrative(ReportLLM(RuntimeError("offline")), session, [], [], [])
    assert out["executive_summary"]
    assert await _booked(rid) == (0, 0, 0, 0.0)


async def test_an_answer_without_usage_is_estimated(session):
    rid = await _run(session.id, 1)
    await write_narrative(ReportLLM({"content": "{}"}), session, [], [], [])
    tokens, used, reply, cost = await _booked(rid)
    assert used > 0 and reply > 0 and tokens == used + reply and cost > 0


async def test_the_known_run_is_charged_else_the_latest_engagement_run(session):
    old, new = await _run(session.id, 1), await _run(session.id, 2)
    planning = await _run(session.id, 3, kind="planning")

    async def book(run_id):
        await usage.book_session_call(session.id, dict(USED), [], ("moonshot", "kimi-k3"), run_id)
        return [(await _booked(r))[0] for r in (old, new, planning)]

    assert await book(old) == [120, 0, 0]
    assert await book(None) == [120, 120, 0]
    assert await book("run-gone") == [120, 240, 0]


async def test_a_session_without_an_engagement_run_is_left_alone(session):
    planning = await _run(session.id, 1, kind="planning")
    await usage.book_session_call(session.id, dict(USED), [], ("moonshot", "kimi-k3"))
    assert await _booked(planning) == (0, 0, 0, 0.0)


async def test_a_report_survives_a_booking_failure(session, monkeypatch):
    rid = await _run(session.id, 1)

    async def broken(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(runs_repo, "set_meters", broken)
    answer = {"content": json.dumps({"executive_summary": "Tested."}), **USED}
    out = await write_narrative(ReportLLM(answer), session, [], [], [])
    assert "Tested" in out["executive_summary"]
    assert await _booked(rid) == (0, 0, 0, 0.0)
