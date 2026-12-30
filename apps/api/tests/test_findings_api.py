"""API tests for manual finding creation, editing, statuses, and audit history (issue #608)."""

import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


@pytest.fixture
def api():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post(
            "/api/v1/sessions",
            json={"name": "Findings API", "client": "QA", "scope": ["*.t"], "targets": ["https://t"]},
        ).json()["id"]
        c.sid = sid
        yield c
        c.delete(f"/api/v1/sessions/{sid}")


def _create(api, **overrides):
    payload = {
        "title": "SQL injection",
        "severity": "high",
        "cvss": 8.2,
        "location": "/login",
        "description": "Unsanitized login query",
        "remediation": "Use parameterized queries",
    }
    payload.update(overrides)
    return api.post(f"/api/v1/sessions/{api.sid}/findings", json=payload)


def test_unauthenticated_requests_are_rejected():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/sessions/ses-1/findings", json={"title": "X", "severity": "low"}).status_code == 401
        assert c.patch("/api/v1/findings/RC-1", json={"title": "Y"}).status_code == 401
        assert c.get("/api/v1/findings/RC-1/history").status_code == 401
        assert c.post("/api/v1/findings/RC-1/status", json={"status": "fixed"}).status_code == 401
        assert c.post("/api/v1/findings/RC-1/verify").status_code == 401
        assert c.post("/api/v1/findings/RC-1/merge", json={"duplicateIds": []}).status_code == 401


def test_create_finding_sets_actor_and_records_history(api):
    r = _create(api, createdBy="spoofed", actor="spoofed", runId="run-fake")
    assert r.status_code == 200
    f = r.json()
    assert f["title"] == "SQL injection"
    assert f["severity"] == "high"
    assert f["cvss"] == 8.2
    assert f["runId"] is None
    assert f["createdBy"] == "admin"
    assert f["status"] == "candidate"
    assert f["description"] == "Unsanitized login query"
    assert f["remediation"] == "Use parameterized queries"

    hr = api.get(f"/api/v1/findings/{f['id']}/history")
    assert hr.status_code == 200
    hist = hr.json()
    assert len(hist) == 1
    assert hist[0]["action"] == "created"
    assert hist[0]["actor"] == "admin"
    assert hist[0]["findingId"] == f["id"]
    assert hist[0]["sessionId"] == api.sid
    assert hist[0]["changes"]["title"] == {"from": None, "to": "SQL injection"}
    assert "createdAt" in hist[0]


def test_create_finding_validation_and_missing_session(api):
    assert _create(api, title="   ").status_code == 422
    assert _create(api, severity="urgent").status_code == 422
    assert _create(api, cvss=-0.1).status_code == 422
    assert _create(api, cvss=10.1).status_code == 422
    assert _create(api, cvssVector="CVSS:3.1/INVALID").status_code == 422
    r = api.post("/api/v1/sessions/ses-missing/findings", json={"title": "X", "severity": "low"})
    assert r.status_code == 404


def test_patch_finding_partial_update_preserves_fields_and_tracks_diff(api):
    f = _create(api).json()
    r = api.patch(f"/api/v1/findings/{f['id']}", json={"title": "Blind SQL injection", "severity": "critical"})
    assert r.status_code == 200
    updated = r.json()
    assert updated["title"] == "Blind SQL injection"
    assert updated["severity"] == "critical"
    assert updated["cvss"] == 8.2
    assert updated["location"] == "/login"
    assert updated["description"] == "Unsanitized login query"
    assert updated["remediation"] == "Use parameterized queries"
    assert updated["updatedAt"] is not None

    hist = api.get(f"/api/v1/findings/{f['id']}/history").json()
    assert len(hist) == 2
    assert hist[1]["action"] == "edited"
    assert hist[1]["actor"] == "admin"
    assert hist[1]["changes"] == {
        "title": {"from": "SQL injection", "to": "Blind SQL injection"},
        "severity": {"from": "high", "to": "critical"},
    }


def test_patch_finding_explicit_null_and_noop(api):
    f = _create(api).json()
    r = api.patch(f"/api/v1/findings/{f['id']}", json={"description": None})
    assert r.status_code == 200
    assert r.json()["description"] is None
    assert r.json()["remediation"] == "Use parameterized queries"

    count_before = len(api.get(f"/api/v1/findings/{f['id']}/history").json())
    updated_before = api.get(f"/api/v1/findings/{f['id']}").json()["updatedAt"]
    noop = api.patch(f"/api/v1/findings/{f['id']}", json={"title": "  SQL injection  ", "cvss": 8.2})
    assert noop.status_code == 200
    assert noop.json()["updatedAt"] == updated_before
    assert len(api.get(f"/api/v1/findings/{f['id']}/history").json()) == count_before


def test_patch_finding_validation_and_404(api):
    f = _create(api).json()
    for bad in (
        {"title": ""},
        {"title": "   "},
        {"title": None},
        {"severity": "bogus"},
        {"severity": None},
        {"cvss": -0.1},
        {"cvss": 10.1},
        {"cvss": None},
        {"location": None},
        {"cvssVector": "CVSS:3.1/BAD"},
    ):
        assert api.patch(f"/api/v1/findings/{f['id']}", json=bad).status_code == 422
    assert api.patch("/api/v1/findings/RC-missing", json={"title": "New"}).status_code == 404
    assert api.get("/api/v1/findings/RC-missing/history").status_code == 404


def test_status_verify_and_merge_record_audit_history(api):
    primary = _create(api, title="XSS", location="/search").json()
    dup = _create(api, title="XSS reflected", location="/search").json()

    v = api.post(f"/api/v1/findings/{primary['id']}/verify")
    assert v.status_code == 200
    assert v.json()["status"] == "verified"
    # Repeating verify is a no-op
    assert api.post(f"/api/v1/findings/{primary['id']}/verify").status_code == 200

    s_fixed = api.post(f"/api/v1/findings/{primary['id']}/status", json={"status": "fixed"})
    assert s_fixed.status_code == 200
    assert s_fixed.json()["status"] == "fixed"
    # Repeating same status is a no-op
    assert api.post(f"/api/v1/findings/{primary['id']}/status", json={"status": "fixed"}).status_code == 200

    s_acc = api.post(f"/api/v1/findings/{primary['id']}/status", json={"status": "accepted_risk"})
    assert s_acc.status_code == 200
    assert s_acc.json()["status"] == "accepted_risk"

    assert api.post(f"/api/v1/findings/{primary['id']}/status", json={"status": "unknown"}).status_code == 422
    assert api.post("/api/v1/findings/RC-missing/status", json={"status": "fixed"}).status_code == 404

    p_hist = api.get(f"/api/v1/findings/{primary['id']}/history").json()
    assert [h["action"] for h in p_hist] == ["created", "status_changed", "status_changed", "status_changed"]
    assert p_hist[1]["changes"] == {"status": {"from": "candidate", "to": "verified"}}
    assert p_hist[2]["changes"] == {"status": {"from": "verified", "to": "fixed"}}
    assert p_hist[3]["changes"] == {"status": {"from": "fixed", "to": "accepted_risk"}}
    assert all(h["actor"] == "admin" for h in p_hist)

    m = api.post(f"/api/v1/findings/{primary['id']}/merge", json={"duplicateIds": [dup["id"]]})
    assert m.status_code == 200
    assert m.json()["id"] == primary["id"]
    dup_after = api.get(f"/api/v1/findings/{dup['id']}").json()
    assert dup_after["status"] == "dismissed"
    dup_hist = api.get(f"/api/v1/findings/{dup['id']}/history").json()
    assert [h["action"] for h in dup_hist] == ["created", "status_changed"]
    assert dup_hist[1]["actor"] == "admin"
    assert dup_hist[1]["changes"] == {"status": {"from": "candidate", "to": "dismissed"}}
