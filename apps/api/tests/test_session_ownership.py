"""Rules, evidence and decisions stay inside the session named in the path."""

import asyncio
from types import SimpleNamespace

import pytest
from app.routers import interceptions, resources
from fastapi import HTTPException
from redcell_core.models import ProxyEntry
from redcell_core.models.interception import InterceptionEvent, InterceptionRule
from redcell_core.schemas import BindEvidenceInput, DecideInterceptionEventInput


class FakeDb:
    def __init__(self, *rows):
        self.rows = {(type(r), r.id): r for r in rows}
        self.deleted = []

    async def get(self, model, key, **_kwargs):
        return self.rows.get((model, key))

    async def delete(self, row):
        self.deleted.append(row.id)

    async def flush(self):
        pass

    async def commit(self):
        pass


@pytest.fixture(autouse=True)
def sessions(monkeypatch):
    async def get(_s, sid):
        return SimpleNamespace(id=sid)

    monkeypatch.setattr(interceptions.sessions_repo, "get", get)
    monkeypatch.setattr(resources.sessions_repo, "get", get)


@pytest.fixture
def finding(monkeypatch):
    async def get(_s, fid):
        return SimpleNamespace(id=fid, session_id="ses-a", title="Finding")

    async def for_finding(_s, _fid):
        return []

    monkeypatch.setattr(resources.findings_repo, "get", get)
    monkeypatch.setattr(resources.proxy_repo, "for_finding", for_finding)


def _rule():
    return InterceptionRule(id="ir-1", session_id="ses-a", pattern="x")


def test_a_rule_is_not_deleted_through_another_session():
    db = FakeDb(_rule())
    with pytest.raises(HTTPException) as err:
        asyncio.run(interceptions.delete_rule("ses-b", "ir-1", db))
    assert err.value.status_code == 404
    assert db.deleted == []


def test_a_rule_is_deleted_through_its_own_session():
    db = FakeDb(_rule())
    asyncio.run(interceptions.delete_rule("ses-a", "ir-1", db))
    assert db.deleted == ["ir-1"]


def test_evidence_is_not_listed_through_another_session(finding):
    with pytest.raises(HTTPException) as err:
        asyncio.run(resources.finding_evidence("ses-b", "RC-1", FakeDb()))
    assert err.value.status_code == 404


def test_evidence_is_not_bound_through_another_session(finding):
    entry = ProxyEntry(id="px-b", session_id="ses-b")
    with pytest.raises(HTTPException) as err:
        asyncio.run(resources.bind_evidence("ses-b", "RC-1", BindEvidenceInput(entry_ids=["px-b"]), FakeDb(entry)))
    assert err.value.status_code == 404
    assert entry.finding_id is None


def test_only_traffic_from_the_same_session_is_bound(finding):
    own = ProxyEntry(id="px-a", session_id="ses-a")
    other = ProxyEntry(id="px-b", session_id="ses-b")
    body = BindEvidenceInput(entry_ids=["px-a", "px-b"])
    asyncio.run(resources.bind_evidence("ses-a", "RC-1", body, FakeDb(own, other)))
    assert own.finding_id == "RC-1"
    assert other.finding_id is None


@pytest.mark.parametrize("claimed", ["timeout", "system", "rule"])
@pytest.mark.parametrize("for_run", [False, True])
def test_the_server_records_who_decided(monkeypatch, claimed, for_run):
    event = InterceptionEvent(id="ie-1", run_id="run-1", session_id="ses-a", tool_name="shell_exec",
                              arguments={}, status="pending", created_at="2099-01-01T00:00:00+00:00")
    swept = []

    async def publish(_channel, _payload):
        pass

    async def run(_s, _rid):
        return SimpleNamespace(status="running")

    async def refresh(_row, **_kwargs):
        pass

    async def approve(_rid, _tool):
        pass

    async def sweep(_s, _rid, _status, decided_by, **_kwargs):
        swept.append(decided_by)
        return []

    db = FakeDb(event)
    db.refresh = refresh
    monkeypatch.setattr(interceptions.bus, "publish_json", publish)
    monkeypatch.setattr(interceptions.runs_repo, "get", run)
    monkeypatch.setattr(interceptions.steer, "approve_tool_for_run", approve)
    monkeypatch.setattr(interceptions.interceptions_repo, "decide_pending_for_run", sweep)
    body = DecideInterceptionEventInput.model_validate(
        {"status": "approved", "decidedBy": claimed, "approveToolForRun": for_run})
    result = asyncio.run(interceptions.decide_event("ses-a", "ie-1", body, db))
    assert result.status == "approved"
    assert result.decided_by == "human"
    assert swept == (["human"] if for_run else [])
