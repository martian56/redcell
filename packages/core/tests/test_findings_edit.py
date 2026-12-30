"""Finding editing, manual creation, statuses, schemas, and audit history (issue #608)."""

import json
import math
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from redcell_core import cvss as cvss_utils
from redcell_core.db import session_scope
from redcell_core.engine.reporting import generate as generate_mod
from redcell_core.models import Finding, FindingHistory
from redcell_core.repositories import finding_history as history_repo
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.schemas import CreateFindingInput, FindingHistoryEntry, UpdateFindingInput
from redcell_core.schemas import Finding as FindingSchema


async def _session(s, name="T"):
    return await sessions_repo.create(s, {"name": name, "client": "C", "scope": [], "targets": []})


def test_finding_model_has_new_nullable_columns():
    cols = Finding.__table__.c
    for name in ("description", "created_by", "updated_at"):
        assert name in cols
        assert cols[name].nullable is True


def test_finding_history_model_schema_and_indexes():
    table = FindingHistory.__table__
    for name in ("id", "finding_id", "session_id", "action", "actor", "changes", "created_at"):
        assert name in table.c
    index_names = {idx.name for idx in table.indexes}
    assert "ix_finding_history_finding_created" in index_names
    assert not hasattr(history_repo, "update")
    assert not hasattr(history_repo, "delete")


def test_valid_statuses_include_fixed_and_accepted_risk():
    assert "fixed" in findings_repo.VALID_STATUSES
    assert "accepted_risk" in findings_repo.VALID_STATUSES
    assert "dismissed" in findings_repo.VALID_STATUSES
    assert len(set(findings_repo.VALID_STATUSES)) == len(findings_repo.VALID_STATUSES)
    for status in ("candidate", "verified", "dismissed", "inconclusive", "fixed", "accepted_risk"):
        assert status in findings_repo.VALID_STATUSES


def test_cvss_and_severity_validators():
    assert cvss_utils.validate_cvss(0.0) == 0.0
    assert cvss_utils.validate_cvss(10.0) == 10.0
    assert cvss_utils.validate_cvss(7.54) == 7.5
    assert cvss_utils.validate_severity("HIGH") == "high"
    for bad in (-0.1, 10.1, 10**400, float("nan"), float("inf"), float("-inf"), True, False, None, "abc"):
        with pytest.raises(ValueError):
            cvss_utils.validate_cvss(bad)
    for bad_sev in ("urgent", "blocker", "", None, 123):
        with pytest.raises(ValueError):
            cvss_utils.validate_severity(bad_sev)

    base = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
    valid_opt = f"{base}/E:P/RL:O/RC:C/CR:H/MAC:L/MI:H"
    assert cvss_utils.normalize_vector(valid_opt.lower()) == valid_opt
    for bad_vec in (f"{base}/FOO:BAR", f"{base}/E:Z", f"{base}/RL:BAD", f"{base}/MAC:P"):
        with pytest.raises(ValueError):
            cvss_utils.normalize_vector(bad_vec)


def test_schemas_camel_case_and_partial_update_validation():
    created = CreateFindingInput(
        title="  SQL injection  ",
        severity="HIGH",
        cvss=8.2,
        location="/login",
        description="Unsanitized input",
        remediation="Use parameterized queries",
        status="accepted_risk",
    )
    assert created.title == "SQL injection"
    assert created.severity == "high"
    dumped = created.model_dump(by_alias=True)
    assert "cvssVector" in dumped

    patch = UpdateFindingInput.model_validate({"title": "Updated title", "description": None})
    assert patch.model_fields_set == {"title", "description"}
    assert patch.title == "Updated title"
    assert patch.description is None

    for bad_payload in (
        {"title": "   "},
        {"title": None},
        {"severity": "bogus"},
        {"severity": None},
        {"cvss": -0.1},
        {"cvss": 10.1},
        {"cvss": math.nan},
        {"cvss": math.inf},
        {"cvss": -math.inf},
        {"cvss": None},
        {"location": None},
        {"cvssVector": "CVSS:3.1/BAD"},
        {"status": "fixed"},
        {"evidenceResponse": ""},
    ):
        with pytest.raises(ValidationError):
            UpdateFindingInput.model_validate(bad_payload)

    entry = FindingHistoryEntry(
        id="fh-12345678",
        finding_id="RC-12345678",
        session_id="ses-12345678",
        action="edited",
        actor="alice",
        changes={"title": {"from": "Old", "to": "New"}},
        created_at="2026-12-29T00:00:00+00:00",
    )
    payload = entry.model_dump(by_alias=True)
    assert payload["findingId"] == "RC-12345678"
    assert payload["sessionId"] == "ses-12345678"
    assert payload["createdAt"] == "2026-12-29T00:00:00+00:00"

    finding_out = FindingSchema(
        id="RC-1",
        session_id="ses-1",
        title="XSS",
        severity="medium",
        cvss=5.4,
        description="Reflected",
        created_by="alice",
        updated_at="2026-12-29T00:00:00+00:00",
        created_at="2026-12-29T00:00:00+00:00",
    ).model_dump(by_alias=True)
    assert finding_out["createdBy"] == "alice"
    assert finding_out["updatedAt"] == "2026-12-29T00:00:00+00:00"


@pytest.mark.asyncio
async def test_manual_create_sets_actor_and_records_created_history():
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {
                "session_id": sess.id,
                "title": "  Missing HSTS  ",
                "severity": "MEDIUM",
                "location": " https://example.com ",
                "description": "Strict-Transport-Security header missing.",
                "remediation": "Send Strict-Transport-Security header.",
                "created_by": "spoofed-user",
            },
            actor="alice",
        )
        assert f.title == "Missing HSTS"
        assert f.severity == "medium"
        assert f.cvss == cvss_utils.DEFAULT_SCORE["medium"]
        assert f.location == "https://example.com"
        assert f.description == "Strict-Transport-Security header missing."
        assert f.run_id is None
        assert f.created_by == "alice"

        hist = await history_repo.list_for_finding(s, f.id)
        assert len(hist) == 1
        assert hist[0].action == "created"
        assert hist[0].actor == "alice"
        assert hist[0].session_id == sess.id
        assert hist[0].changes["title"] == {"from": None, "to": "Missing HSTS"}
        assert hist[0].changes["description"] == {
            "from": None,
            "to": "Strict-Transport-Security header missing.",
        }


@pytest.mark.asyncio
async def test_partial_update_preserves_unspecified_fields_and_tracks_diff():
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {
                "session_id": sess.id,
                "title": "SQLi",
                "severity": "high",
                "cvss": 8.0,
                "location": "/search",
                "description": "Initial description",
                "remediation": "Parameterize query",
                "cwe": "CWE-89",
            },
            actor="alice",
        )
        updated = await findings_repo.update(
            s,
            f.id,
            {"title": "Blind SQLi", "cvss": 8.8},
            actor="bob",
        )
        assert updated is not None
        assert updated.title == "Blind SQLi"
        assert updated.cvss == 8.8
        assert updated.severity == "high"
        assert updated.location == "/search"
        assert updated.description == "Initial description"
        assert updated.remediation == "Parameterize query"
        assert updated.cwe == "CWE-89"
        assert updated.updated_at is not None

        hist = await history_repo.list_for_finding(s, f.id)
        assert len(hist) == 2
        assert hist[1].action == "edited"
        assert hist[1].actor == "bob"
        assert hist[1].changes == {
            "title": {"from": "SQLi", "to": "Blind SQLi"},
            "cvss": {"from": 8.0, "to": 8.8},
        }


@pytest.mark.asyncio
async def test_report_uses_the_fields_the_operator_changed(monkeypatch):
    stored = []

    async def put(_bucket, _key, data, _content_type):
        stored.append(json.loads(data))

    class Llm:
        cfg = SimpleNamespace(provider="fake", model="fake-1")

        def __init__(self, *_args, **_kwargs):
            pass

        async def complete(self, _messages):
            return {"content": json.dumps({"executive_summary": "Summary.", "findings": {
                fid: {"impact": "Impact.", "remediation": "Model advice."} for fid in (edited.id, untouched.id)}})}

    async def no_booking(*_args, **_kwargs):
        return None

    monkeypatch.setattr(generate_mod.storage, "put", put)
    monkeypatch.setattr("redcell_core.engine.llm.LlmClient", Llm)
    monkeypatch.setattr("redcell_core.engine.llm.has_usable_credentials", lambda *_args: True)
    monkeypatch.setattr("redcell_core.engine.reporting.narrative.book_session_call", no_booking)
    async with session_scope() as s:
        sess = await _session(s)
        other = await _session(s, name="Other")
        base = {"severity": "low", "location": "/", "remediation": "Agent advice."}
        edited = await findings_repo.create(s, {"session_id": sess.id, "title": "Edited", **base})
        untouched = await findings_repo.create(s, {"session_id": sess.id, "title": "Untouched", **base})
        elsewhere = await findings_repo.create(s, {"session_id": other.id, "title": "Elsewhere", **base})
        await findings_repo.update(s, edited.id, {"title": "Renamed"}, actor="alice")
        await findings_repo.update(s, edited.id, {"remediation": "Operator advice."}, actor="bob")
        await findings_repo.set_status(s, untouched.id, "verified", actor="alice")
        await findings_repo.update(s, elsewhere.id, {"severity": "high"}, actor="alice")
        assert await history_repo.operator_fields_by_finding(s, sess.id) == {
            edited.id: {"title", "remediation"}, untouched.id: {"status"}}
        report = await reports_repo.create(s, sess.id, "T", ["json"])

    await generate_mod.generate_report(report.id)
    advice = {fid: entry["remediation"] for fid, entry in stored[0]["narrative"]["findings"].items()}
    assert advice == {edited.id: "Operator advice.", untouched.id: "Model advice."}


@pytest.mark.asyncio
async def test_update_noop_does_not_change_updated_at_or_add_history():
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {"session_id": sess.id, "title": "Weak TLS", "severity": "low", "cvss": 3.1, "location": "host:443"},
            actor="alice",
        )
        assert f.updated_at is None
        same = await findings_repo.update(s, f.id, {"title": "  Weak TLS  ", "cvss": 3.1}, actor="bob")
        assert same is not None
        assert same.updated_at is None
        hist = await history_repo.list_for_finding(s, f.id)
        assert len(hist) == 1


@pytest.mark.asyncio
async def test_update_explicit_null_clears_nullable_fields_and_rejects_bad_values():
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {
                "session_id": sess.id,
                "title": "CSRF",
                "severity": "medium",
                "location": "/profile",
                "description": "Missing token",
                "remediation": "Add token",
            },
            actor="alice",
        )
        cleared = await findings_repo.update(s, f.id, {"description": None, "remediation": None}, actor="alice")
        assert cleared.description is None
        assert cleared.remediation is None

        for bad_data in (
            {"title": ""},
            {"title": "   "},
            {"title": None},
            {"severity": "criticalx"},
            {"cvss": -0.1},
            {"cvss": 10.1},
            {"cvss": float("nan")},
            {"cvss": float("inf")},
            {"status": "fixed"},
            {"created_by": "mallory"},
        ):
            with pytest.raises(ValueError):
                await findings_repo.update(s, f.id, bad_data, actor="alice")


@pytest.mark.asyncio
async def test_update_cvss_vector_computes_score():
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {"session_id": sess.id, "title": "RCE", "severity": "high", "cvss": 7.5, "location": "/exec"},
            actor="alice",
        )
        vec = "cvss:3.1/av:n/ac:l/pr:n/ui:n/s:u/c:h/i:h/a:h"
        updated = await findings_repo.update(s, f.id, {"cvss_vector": vec}, actor="alice")
        assert updated.cvss_vector == vec.upper()
        assert updated.cvss == cvss_utils.base_score(vec)
        hist = await history_repo.list_for_finding(s, f.id)
        assert hist[-1].changes["cvss_vector"] == {"from": None, "to": vec.upper()}
        assert hist[-1].changes["cvss"] == {"from": 7.5, "to": cvss_utils.base_score(vec)}


@pytest.mark.asyncio
async def test_update_refuses_a_score_that_contradicts_the_stored_vector():
    vec = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {"session_id": sess.id, "title": "RCE", "severity": "critical", "cvss_vector": vec, "location": "/x"},
            actor="alice",
        )
        with pytest.raises(ValueError, match="CVSS vector"):
            await findings_repo.update(s, f.id, {"cvss": 5.0}, actor="alice")
        assert (f.cvss, f.cvss_vector) == (9.8, vec)
        await findings_repo.update(s, f.id, {"cvss": 5.0, "cvss_vector": None}, actor="alice")
        assert (f.cvss, f.cvss_vector) == (5.0, None)


@pytest.mark.asyncio
async def test_new_statuses_and_status_history_are_distinct_from_dismissed():
    async with session_scope() as s:
        sess = await _session(s)
        f = await findings_repo.create(
            s,
            {"session_id": sess.id, "title": "Header", "severity": "low", "location": "/"},
            actor="alice",
        )
        await findings_repo.set_status(s, f.id, "fixed", actor="bob")
        # Repeating the same status must not add an audit entry
        await findings_repo.set_status(s, f.id, "fixed", actor="bob")
        await findings_repo.set_status(s, f.id, "accepted_risk", actor="carol")
        await findings_repo.set_status(s, f.id, "dismissed", actor="dave")

        hist = await history_repo.list_for_finding(s, f.id)
        assert [h.action for h in hist] == ["created", "status_changed", "status_changed", "status_changed"]
        assert [h.actor for h in hist] == ["alice", "bob", "carol", "dave"]
        assert hist[1].changes == {"status": {"from": "candidate", "to": "fixed"}}
        assert hist[2].changes == {"status": {"from": "fixed", "to": "accepted_risk"}}
        assert hist[3].changes == {"status": {"from": "accepted_risk", "to": "dismissed"}}
        assert hist == sorted(hist, key=lambda h: (h.created_at, h.id))

        # fixed and accepted_risk remain in list_open (distinct from dismissed)
        f2 = await findings_repo.create(
            s, {"session_id": sess.id, "title": "Open Fixed", "severity": "low", "location": "/b"}
        )
        await findings_repo.set_status(s, f2.id, "fixed")
        f3 = await findings_repo.create(
            s, {"session_id": sess.id, "title": "Open Accepted", "severity": "low", "location": "/c"}
        )
        await findings_repo.set_status(s, f3.id, "accepted_risk")
        open_ids = {row.id for row in await findings_repo.list_open(s, sess.id)}
        assert f.id not in open_ids
        assert f2.id in open_ids
        assert f3.id in open_ids


@pytest.mark.asyncio
async def test_merge_records_audit_history_when_actor_provided():
    async with session_scope() as s:
        sess = await _session(s)
        primary = await findings_repo.create(
            s, {"session_id": sess.id, "title": "XSS", "severity": "medium", "location": "/x"}
        )
        dup = await findings_repo.create(
            s, {"session_id": sess.id, "title": "XSS dup", "severity": "medium", "location": "/x"}
        )
        await findings_repo.merge(s, primary.id, [dup.id], actor="alice")
        assert (await findings_repo.get(s, dup.id)).status == "dismissed"
        hist = await history_repo.list_for_finding(s, dup.id)
        assert len(hist) == 1
        assert hist[0].action == "status_changed"
        assert hist[0].actor == "alice"
        assert hist[0].changes == {"status": {"from": "candidate", "to": "dismissed"}}


@pytest.mark.asyncio
async def test_merge_locks_duplicates_and_records_current_status(monkeypatch):
    async with session_scope() as s:
        sess = await _session(s)
        primary = await findings_repo.create(
            s, {"session_id": sess.id, "title": "XSS", "severity": "medium", "location": "/x"}
        )
        dup = await findings_repo.create(
            s, {"session_id": sess.id, "title": "XSS dup", "severity": "medium", "location": "/x", "status": "fixed"}
        )
        locked: list[str] = []
        real_lock = findings_repo.lock

        async def spy_lock(session, fid):
            locked.append(fid)
            return await real_lock(session, fid)

        monkeypatch.setattr(findings_repo, "lock", spy_lock)
        await findings_repo.merge(s, primary.id, [dup.id, dup.id], actor="alice")
        assert locked == [dup.id]
        hist = await history_repo.list_for_finding(s, dup.id)
        assert len(hist) == 1
        assert hist[0].changes == {"status": {"from": "fixed", "to": "dismissed"}}


@pytest.mark.asyncio
async def test_update_missing_finding_returns_none():
    async with session_scope() as s:
        assert await findings_repo.update(s, "RC-missing", {"title": "New"}, actor="alice") is None


@pytest.mark.asyncio
async def test_history_insert_rejects_invalid_action_or_actor():
    async with session_scope() as s:
        with pytest.raises(ValueError):
            await history_repo.insert(
                s,
                finding_id="RC-1",
                session_id="ses-1",
                action="deleted",
                actor="alice",
                changes={},
            )
        with pytest.raises(ValueError):
            await history_repo.insert(
                s,
                finding_id="RC-1",
                session_id="ses-1",
                action="edited",
                actor="   ",
                changes={},
            )
