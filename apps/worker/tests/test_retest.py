import pytest
from redcell_core.db import session_scope
from redcell_core.engine import llm
from redcell_core.models import Notification
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import notifications as notifications_repo
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import settings as settings_repo
from sqlalchemy import select
from worker import tasks
from worker.settings import WorkerSettings


@pytest.fixture
def model(monkeypatch):
    answers = {}

    async def complete(self, messages, tools=None, tool_choice="auto"):
        prompt = messages[0]["content"]
        answer = next(a for title, a in answers.items() if f"vulnerability: {title} at" in prompt)
        if isinstance(answer, Exception):
            raise answer
        return {"content": answer}

    async def get_secret(s, provider):
        return "sk-test", None

    monkeypatch.setattr(llm.LlmClient, "complete", complete)
    monkeypatch.setattr(creds_repo, "get_secret", get_secret)
    return answers


async def _session(*titles, severity="info"):
    async with session_scope() as s:
        (await settings_repo.get(s)).notifications = {}
        ses = await sessions_repo.create(s, {"name": "Retest", "client": "C", "scope": [], "targets": [],
                                             "provider": "moonshot", "model": "kimi-k3"})
        rows = [await findings_repo.create(s, {"session_id": ses.id, "title": t, "severity": severity,
                                               "location": f"/{t}"}) for t in titles]
        return ses.id, [r.id for r in rows]


async def _notes(sid):
    async with session_scope() as s:
        stmt = select(Notification).where(Notification.link.startswith(f"findings?session={sid}")).order_by(Notification.created_at)
        return list((await s.scalars(stmt)).all())


async def _status(fid):
    async with session_scope() as s:
        return (await findings_repo.get(s, fid)).retest_status


async def test_retest_all_sends_one_summary(model):
    model.update({"one": "REPRODUCIBLE", "two": "REPRODUCIBLE, same response", "three": "FIXED",
                  "four": RuntimeError("model offline")})
    sid, fids = await _session("one", "two", "three", "four")
    await tasks.retest_findings({}, sid, fids)
    notes = await _notes(sid)
    assert [n.title for n in notes] == ["Retest finished: 4 findings"]
    assert notes[0].body == (
        "2 marked reproducible, 1 marked fixed, 1 inconclusive (target not contacted). LLM call failed: model offline"
    )
    assert [await _status(f) for f in fids] == ["reproducible", "reproducible", "fixed", "inconclusive"]


async def test_retest_all_leaves_out_results_that_did_not_happen(model):
    model["one"] = "REPRODUCIBLE"
    sid, fids = await _session("one")
    await tasks.retest_findings({}, sid, [*fids, "F-gone"])
    notes = await _notes(sid)
    assert [(n.title, n.body) for n in notes] == [
        ("Retest finished: 1 finding", "1 marked reproducible (target not contacted)"),
    ]


async def test_retest_all_sends_nothing_when_every_finding_is_gone(model):
    sid, _ = await _session()
    await tasks.retest_findings({}, sid, ["F-gone"])
    assert await _notes(sid) == []


async def test_one_broken_retest_does_not_lose_the_summary(model, monkeypatch):
    model.update({"one": "FIXED", "two": "FIXED"})
    sid, fids = await _session("one", "two")
    save = findings_repo.set_retest

    async def set_retest(s, fid, status, evidence):
        if fid == fids[0]:
            raise RuntimeError("write refused")
        return await save(s, fid, status, evidence)

    monkeypatch.setattr(findings_repo, "set_retest", set_retest)
    await tasks.retest_findings({}, sid, fids)
    assert [n.body for n in await _notes(sid)] == [
        f"1 marked fixed, 1 inconclusive (target not contacted). {tasks.RETEST_BROKEN}",
    ]


async def test_a_single_retest_only_reports_a_change(model):
    sid, (fid,) = await _session("one")
    for answer, expected in (("REPRODUCIBLE", 1), ("REPRODUCIBLE", 1), ("FIXED", 2), ("FIXED", 2)):
        model["one"] = answer
        await tasks.retest_finding({}, fid)
        assert len(await _notes(sid)) == expected
    assert [n.title for n in await _notes(sid)] == ["Retest reproducible: one", "Retest fixed: one"]


@pytest.mark.parametrize("reply,status", [
    ("REPRODUCIBLE", "reproducible"),
    ("**Fixed**: the parameter is escaped now.", "fixed"),
    ("Verdict: FIXED", "fixed"),
    ("The issue is still REPRODUCIBLE.", "reproducible"),
    ("FIXED. The earlier REPRODUCIBLE finding no longer applies.", "fixed"),
    ("INCONCLUSIVE, it may be FIXED.", "inconclusive"),
    ("NOT REPRODUCIBLE", "inconclusive"),
    ("**NOT** REPRODUCIBLE", "inconclusive"),
    ("It has not been successfully and completely fixed.", "inconclusive"),
    ("Fixed? No", "inconclusive"),
    ("No change in behaviour was seen. FIXED", "fixed"),
    ("It is no longer reproducible.", "inconclusive"),
    ("It isn't fixed.", "inconclusive"),
    ("Non-reproducible", "inconclusive"),
    ("", "inconclusive"),
])
async def test_the_first_verdict_in_the_reply_counts(model, reply, status):
    model["one"] = reply
    _, (fid,) = await _session("one")
    await tasks.retest_finding({}, fid)
    assert await _status(fid) == status


async def test_an_overlapping_retest_is_compared_with_the_status_it_replaces(model, monkeypatch):
    sid, (fid,) = await _session("one")
    async with session_scope() as s:
        await findings_repo.set_retest(s, fid, "fixed", "")
    complete = llm.LlmClient.complete

    async def overtaken(self, *args, **kwargs):
        monkeypatch.setattr(llm.LlmClient, "complete", complete)
        model["one"] = "REPRODUCIBLE"
        await tasks.retest_finding({}, fid)
        return {"content": "FIXED"}

    monkeypatch.setattr(llm.LlmClient, "complete", overtaken)
    await tasks.retest_finding({}, fid)
    assert await _status(fid) == "fixed"
    assert [n.title for n in await _notes(sid)] == ["Retest reproducible: one", "Retest fixed: one"]


@pytest.mark.parametrize("answer", ["FIXED", RuntimeError("model offline")])
async def test_a_change_whose_notification_failed_is_reported_next_time(model, monkeypatch, answer):
    model["one"] = answer
    sid, (fid,) = await _session("one")

    async def refuse(*args, **kwargs):
        raise RuntimeError("write refused")

    with monkeypatch.context() as m:
        m.setattr(notifications_repo, "notify", refuse)
        with pytest.raises(RuntimeError, match="write refused"):
            await tasks.retest_finding({}, fid)
    assert await _status(fid) is None
    await tasks.retest_finding({}, fid)
    assert len(await _notes(sid)) == 1


async def test_a_single_retest_that_keeps_failing_is_reported_once(model):
    model["one"] = RuntimeError("model offline")
    sid, (fid,) = await _session("one")
    await tasks.retest_finding({}, fid)
    await tasks.retest_finding({}, fid)
    assert [n.title for n in await _notes(sid)] == ["Retest failed: one"]


async def test_a_retest_notification_leaves_the_model_reply_out(model):
    model["one"] = 'INCONCLUSIVE **:{"analysis":{"summary":"Review the source code'
    sid, (fid,) = await _session("one")
    await tasks.retest_finding({}, fid)
    (note,) = await _notes(sid)
    assert note.body == tasks.RETEST_BODY["inconclusive"]
    assert note.link == f"findings?session={sid}&finding={fid}"


def test_the_worker_runs_bulk_retests():
    assert tasks.retest_findings in WorkerSettings.functions


async def test_every_retest_is_booked_on_the_run_that_found_it(model, monkeypatch):
    answered = llm.LlmClient.complete

    async def complete(self, *args, **kwargs):
        return {**await answered(self, *args, **kwargs), "usage_tokens": 12, "input_tokens": 10,
                "output_tokens": 2, "cost": 0.5}

    monkeypatch.setattr(llm.LlmClient, "complete", complete)
    model.update({"one": "FIXED", "two": "no verdict", "three": RuntimeError("model offline")})
    sid, fids = await _session(*model)
    async with session_scope() as s:
        found, later = [(await runs_repo.create(s, {"session_id": sid, "name": "r", "status": "completed",
                                                    "model": "kimi-k3", "started_at": at})).id
                        for at in ("2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z")]
        for fid in fids:
            (await findings_repo.get(s, fid)).run_id = found
    await tasks.retest_findings({}, sid, fids)
    async with session_scope() as s:
        runs = [await runs_repo.get(s, rid) for rid in (found, later)]
        assert [(r.tokens, r.cost_usd) for r in runs] == [(24, 1.0), (0, 0.0)]
