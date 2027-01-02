"""DB-free unit tests for apps/api/app/routers/interceptions.py."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app import deps
from app.routers import interceptions as interceptions_router
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redcell_core.bus import interception_channel
from redcell_core.signing import nonce_if_valid


class _FakeSession:
    def __init__(self, log: list[str] | None = None) -> None:
        self.log = log if log is not None else []
        self.refreshed: list[tuple[object, bool]] = []

    async def refresh(self, obj, with_for_update: bool = False) -> None:
        self.refreshed.append((obj, with_for_update))

    async def commit(self) -> None:
        self.log.append("commit")


class _FakeBus:
    def __init__(self, log: list[str] | None = None) -> None:
        self.log = log if log is not None else []
        self.published: list[tuple[str, dict]] = []

    async def publish_json(self, channel: str, payload: dict) -> None:
        self.log.append(f"publish:{channel}")
        self.published.append((channel, payload))


def _rule_row(rule_id: str = "ir-1", session_id: str = "ses-1", **overrides):
    data = {
        "id": rule_id,
        "session_id": session_id,
        "pattern": "nmap",
        "pattern_type": "prefix",
        "tool_filter": "shell_exec",
        "action": "deny",
        "created_at": "2026-12-01T10:00:00Z",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _event_row(event_id: str = "ie-1", session_id: str = "ses-1", run_id: str = "run-1", **overrides):
    data = {
        "id": event_id,
        "run_id": run_id,
        "session_id": session_id,
        "agent_id": "ag-1",
        "tool_name": "shell_exec",
        "arguments": {"command": "id"},
        "rule_id": None,
        "status": "pending",
        "decided_by": None,
        "decided_at": None,
        "created_at": "2026-12-01T10:00:00Z",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _make_client(fake_session: _FakeSession) -> TestClient:
    app = FastAPI()
    app.include_router(interceptions_router.router)

    async def override_db():
        return fake_session

    async def override_user():
        return SimpleNamespace(id="u-1", username="admin")

    app.dependency_overrides[deps.db] = override_db
    app.dependency_overrides[interceptions_router.current_user] = override_user
    return TestClient(app)


def _patch_env(monkeypatch, *, session_exists: bool = True):
    log: list[str] = []
    fake_session = _FakeSession(log)
    fake_bus = _FakeBus(log)
    calls: dict = {
        "log": log,
        "list_rules": [],
        "create_rule": [],
        "delete_rule": [],
        "list_events": [],
        "decide_event": [],
        "decide_pending_for_run": [],
        "approve_tool_for_run": [],
    }

    async def fake_get_session(_s, sid):
        if session_exists:
            return SimpleNamespace(id=sid)
        return None

    async def fake_list_rules(_s, sid):
        calls["list_rules"].append(sid)
        return [_rule_row(session_id=sid)]

    async def fake_create_rule(_s, data):
        calls["create_rule"].append(dict(data))
        return _rule_row(**data)

    async def fake_delete_rule(_s, _sid, rule_id):
        calls["delete_rule"].append(rule_id)
        return True

    async def fake_list_events(_s, sid, *, status=None, limit=None, offset=0):
        calls["list_events"].append((sid, status, limit, offset))
        return [_event_row(session_id=sid)]

    async def fake_get_event(_s, _event_id):
        return _event_row()

    async def fake_lock_event(_s, _event_id):
        return _event_row()

    async def fake_decide_event(_s, event_id, status, decided_by):
        calls["decide_event"].append((event_id, status, decided_by))
        return _event_row(event_id=event_id, status=status, decided_by=decided_by, decided_at="2026-12-01T10:01:00Z")

    async def fake_decide_pending(_s, run_id, status, decided_by, *, tool_name=None, exclude_event_id=None):
        calls["decide_pending_for_run"].append((run_id, status, decided_by, tool_name, exclude_event_id))
        return []

    async def fake_get_run(_s, run_id):
        return SimpleNamespace(id=run_id, status="running")

    async def fake_approve_tool(run_id, tool_name):
        calls["approve_tool_for_run"].append((run_id, tool_name))

    monkeypatch.setattr(interceptions_router.sessions_repo, "get", fake_get_session)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "list_rules", fake_list_rules)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "create_rule", fake_create_rule)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "delete_rule", fake_delete_rule)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "list_events", fake_list_events)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "get_event", fake_get_event)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "lock_event", fake_lock_event)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "decide_event", fake_decide_event)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "decide_pending_for_run", fake_decide_pending)
    monkeypatch.setattr(interceptions_router.runs_repo, "get", fake_get_run)
    monkeypatch.setattr(interceptions_router.steer, "approve_tool_for_run", fake_approve_tool)
    monkeypatch.setattr(interceptions_router, "bus", fake_bus)
    return fake_session, fake_bus, calls


def test_router_requires_current_user_dependency():
    assert any(dep.dependency is interceptions_router.current_user for dep in interceptions_router.router.dependencies)


def test_rules_crud_and_session_404s(monkeypatch):
    fake_session, _, calls = _patch_env(monkeypatch)
    with _make_client(fake_session) as client:
        listed = client.get("/sessions/ses-1/interception-rules")
        assert listed.status_code == 200
        assert listed.json()[0]["patternType"] == "prefix"
        assert calls["list_rules"] == ["ses-1"]

        created = client.post(
            "/sessions/ses-1/interception-rules",
            json={"pattern": "sqlmap", "patternType": "literal", "toolFilter": "shell_exec", "action": "pause"},
        )
        assert created.status_code == 200
        assert created.json()["action"] == "pause"
        assert calls["create_rule"] == [{
            "session_id": "ses-1",
            "pattern": "sqlmap",
            "pattern_type": "literal",
            "tool_filter": "shell_exec",
            "action": "pause",
        }]

        invalid = client.post(
            "/sessions/ses-1/interception-rules",
            json={"pattern": "rm -rf (/", "patternType": "regex", "action": "deny"},
        )
        assert invalid.status_code == 422
        assert len(calls["create_rule"]) == 1

        deleted = client.delete("/sessions/ses-1/interception-rules/ir-1")
        assert deleted.status_code == 204
        assert calls["delete_rule"] == ["ir-1"]

        async def delete_missing(_s, _sid, _rule_id):
            return False

        monkeypatch.setattr(interceptions_router.interceptions_repo, "delete_rule", delete_missing)
        assert client.delete("/sessions/ses-1/interception-rules/missing").status_code == 404

    missing_session, _, missing_calls = _patch_env(monkeypatch, session_exists=False)
    with _make_client(missing_session) as client:
        assert client.get("/sessions/unknown/interception-rules").status_code == 404
        assert client.post("/sessions/unknown/interception-rules", json={"pattern": "nmap"}).status_code == 404
        assert client.delete("/sessions/unknown/interception-rules/ir-1").status_code == 404
        assert client.get("/sessions/unknown/interception-events").status_code == 404
        assert client.post(
            "/sessions/unknown/interception-events/ie-1/decide", json={"status": "approved"}
        ).status_code == 404
    assert missing_calls["list_rules"] == []
    assert missing_calls["create_rule"] == []
    assert missing_calls["delete_rule"] == []
    assert missing_calls["list_events"] == []


def test_list_events_forwards_filters_and_validates_bounds(monkeypatch):
    fake_session, _, calls = _patch_env(monkeypatch)
    with _make_client(fake_session) as client:
        resp = client.get("/sessions/ses-1/interception-events?status=pending&limit=25&offset=5")
        assert resp.status_code == 200
        assert resp.json()[0]["toolName"] == "shell_exec"
        assert calls["list_events"] == [("ses-1", "pending", 25, 5)]

        assert client.get("/sessions/ses-1/interception-events?limit=0").status_code == 422
        assert client.get("/sessions/ses-1/interception-events?limit=1001").status_code == 422
        assert client.get("/sessions/ses-1/interception-events?offset=-1").status_code == 422


@pytest.mark.parametrize(
    ("body", "expected_status"),
    [
        ({"status": "pending"}, 422),
        ({"status": "denied", "approveToolForRun": True}, 422),
    ],
)
def test_decide_event_rejects_invalid_payloads(monkeypatch, body, expected_status):
    fake_session, fake_bus, calls = _patch_env(monkeypatch)
    with _make_client(fake_session) as client:
        resp = client.post("/sessions/ses-1/interception-events/ie-1/decide", json=body)
        assert resp.status_code == expected_status
    assert calls["decide_event"] == []
    assert fake_bus.published == []


@pytest.mark.parametrize(
    ("existing", "locked", "run", "body", "expected_code"),
    [
        (None, _event_row(), SimpleNamespace(id="run-1", status="running"), {"status": "approved"}, 404),
        (_event_row(session_id="other"), _event_row(), SimpleNamespace(id="run-1", status="running"),
         {"status": "approved"}, 404),
        (_event_row(), None, SimpleNamespace(id="run-1", status="running"), {"status": "approved"}, 404),
        (_event_row(), _event_row(status="denied"), SimpleNamespace(id="run-1", status="running"),
         {"status": "approved"}, 409),
        (_event_row(), _event_row(), None, {"status": "approved", "approveToolForRun": True}, 409),
        (_event_row(), _event_row(), SimpleNamespace(id="run-1", status="stopped"),
         {"status": "approved", "approveToolForRun": True}, 409),
    ],
)
def test_decide_event_handles_missing_and_conflict_states(monkeypatch, existing, locked, run, body, expected_code):
    fake_session, fake_bus, calls = _patch_env(monkeypatch)

    async def fake_get_event(_s, _event_id):
        return existing

    async def fake_lock_event(_s, _event_id):
        return locked

    async def fake_get_run(_s, _run_id):
        return run

    monkeypatch.setattr(interceptions_router.interceptions_repo, "get_event", fake_get_event)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "lock_event", fake_lock_event)
    monkeypatch.setattr(interceptions_router.runs_repo, "get", fake_get_run)

    with _make_client(fake_session) as client:
        resp = client.post("/sessions/ses-1/interception-events/ie-1/decide", json=body)
        assert resp.status_code == expected_code
    assert calls["decide_event"] == []
    assert calls["approve_tool_for_run"] == []
    assert fake_bus.published == []


@pytest.mark.parametrize("status", ["approved", "denied"])
def test_decide_event_commits_before_publishing_signed_decision(monkeypatch, status):
    fake_session, fake_bus, calls = _patch_env(monkeypatch)
    with _make_client(fake_session) as client:
        resp = client.post(
            "/sessions/ses-1/interception-events/ie-1/decide",
            json={"status": status, "decidedBy": "alice"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == status
        assert resp.json()["decidedBy"] == "human"

    assert calls["decide_event"] == [("ie-1", status, "human")]
    assert calls["approve_tool_for_run"] == []
    assert calls["decide_pending_for_run"] == []
    channel = interception_channel("ie-1")
    assert calls["log"] == ["commit", f"publish:{channel}"]
    assert len(fake_bus.published) == 1
    pub_channel, payload = fake_bus.published[0]
    assert pub_channel == channel
    assert nonce_if_valid(channel, payload) is not None
    assert payload["status"] == status
    assert payload["approveToolForRun"] is False


def test_decide_event_approve_tool_for_run_locks_run_and_publishes_extra_channels(monkeypatch):
    fake_session, fake_bus, calls = _patch_env(monkeypatch)
    run_obj = SimpleNamespace(id="run-1", status="running")

    async def fake_get_run(_s, _run_id):
        return run_obj

    async def fake_decide_pending(_s, run_id, status, decided_by, *, tool_name=None, exclude_event_id=None):
        calls["decide_pending_for_run"].append((run_id, status, decided_by, tool_name, exclude_event_id))
        return [_event_row(event_id="ie-2", status=status), _event_row(event_id="ie-3", status=status)]

    monkeypatch.setattr(interceptions_router.runs_repo, "get", fake_get_run)
    monkeypatch.setattr(interceptions_router.interceptions_repo, "decide_pending_for_run", fake_decide_pending)

    with _make_client(fake_session) as client:
        resp = client.post(
            "/sessions/ses-1/interception-events/ie-1/decide",
            json={"status": "approved", "approveToolForRun": True},
        )
        assert resp.status_code == 200

    assert fake_session.refreshed == [(run_obj, True)]
    assert calls["approve_tool_for_run"] == [("run-1", "shell_exec")]
    assert calls["decide_pending_for_run"] == [("run-1", "approved", "human", "shell_exec", "ie-1")]
    expected_channels = [interception_channel(eid) for eid in ("ie-1", "ie-2", "ie-3")]
    assert calls["log"] == ["commit", *(f"publish:{ch}" for ch in expected_channels)]
    for (pub_channel, payload), expected_channel in zip(fake_bus.published, expected_channels, strict=True):
        assert pub_channel == expected_channel
        assert nonce_if_valid(expected_channel, payload) is not None
        assert payload["status"] == "approved"
        assert payload["approveToolForRun"] is True
