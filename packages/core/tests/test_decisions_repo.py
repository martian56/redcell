"""Decision log repository: open, close, and per-run listing (issues #294, #296)."""

import pytest
from redcell_core.models import Agent, Decision
from redcell_core.repositories import decisions as decisions_repo
from redcell_core.repositories import ids


@pytest.fixture
async def session():
    from redcell_core.db import session_scope

    async with session_scope() as s:
        yield s


def _run_id() -> str:
    return ids.new_id("run-dec")


async def test_open_creates_a_pending_decision(session):
    rid = _run_id()
    row = await decisions_repo.open(session, run_id=rid, session_id="ses-dec", agent="orchestrator",
                                    tool="delegate", args='{"agent": "recon"}', rationale="map the host",
                                    tokens=42)
    assert row.id.startswith("dec")
    stored = await session.get(Decision, row.id)
    assert stored is not None
    assert stored.outcome == "pending"
    assert stored.result_summary == ""
    assert stored.parent_id is None
    assert stored.tokens == 42
    assert stored.rationale == "map the host"
    assert stored.ts


async def test_close_sets_summary_and_outcome(session):
    rid = _run_id()
    row = await decisions_repo.open(session, run_id=rid, session_id="ses-dec", agent="recon",
                                    tool="run_command", args='{"command": "id"}', intent="enumerate",
                                    parent_id="dec-parent")
    await decisions_repo.close(session, row.id, result_summary="uid=0(root)", outcome="ok")
    stored = await session.get(Decision, row.id)
    assert stored.result_summary == "uid=0(root)"
    assert stored.outcome == "ok"
    assert stored.parent_id == "dec-parent"
    assert stored.intent == "enumerate"


async def test_close_missing_decision_is_a_noop(session):
    await decisions_repo.close(session, "dec-missing", result_summary="x", outcome="error")


async def test_list_for_run_is_ordered_oldest_first(session):
    rid = _run_id()
    tools = ["set_phase", "delegate", "record_finding"]
    for tool in tools:
        await decisions_repo.open(session, run_id=rid, session_id="ses-dec", agent="orchestrator",
                                  tool=tool, args="{}")
    await decisions_repo.open(session, run_id=_run_id(), session_id="ses-dec", agent="orchestrator",
                              tool="finish", args="{}")
    rows = await decisions_repo.list_for_run(session, rid)
    assert [r.tool for r in rows] == tools
    assert [r.seq for r in rows] == sorted(r.seq for r in rows)
    page = await decisions_repo.list_for_run(session, rid, limit=1, offset=1)
    assert [r.tool for r in page] == ["delegate"]


async def test_list_for_one_agent_newest_first(session):
    rid = _run_id()
    recon = Agent(id="ag-recon", run_id=rid, name="recon", role="executor")
    for agent, tool in (("recon", "nmap_scan"), ("web", "run_command"), ("recon", "report")):
        await decisions_repo.open(session, run_id=rid, session_id="ses-dec", agent=agent, tool=tool, args="{}")
    rows = await decisions_repo.list_for_run(session, rid, owner=recon, newest=True)
    assert [r.tool for r in rows] == ["report", "nmap_scan"]
