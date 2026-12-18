"""Tests for recording findings whose CWE citation must be validated (issue #304).

Findings reference a session by id, and the sessions table is a real foreign
key target, so each test creates the session row it needs. Session ids are
unique per test so list_invalid_cwe() only ever sees the rows its own test
created.
"""

import pytest
from redcell_core.cwe import validate_cwe
from redcell_core.models.finding import Finding
from redcell_core.models.session import Session
from redcell_core.repositories import findings as findings_repo


@pytest.fixture
async def session():
    from redcell_core.db import session_scope

    async with session_scope() as s:
        yield s


async def _ensure_session(s, sid: str) -> None:
    """Create the sessions row the findings table points at."""
    if await s.get(Session, sid) is None:
        s.add(Session(id=sid, name="cwe-test", client="pytest", created_at="2026-01-01T00:00:00"))
        await s.flush()


class TestRecordTimeValidation:
    async def test_valid_citation_is_normalized_on_record(self, session):
        await _ensure_session(session, "ses-cwe-normalize")
        row = await findings_repo.create(
            session,
            {"session_id": "ses-cwe-normalize", "title": "SQLi", "severity": "critical", "cwe": "cwe-89"},
        )
        assert row.cwe == "CWE-89"
        assert validate_cwe(row.cwe).valid is True

    async def test_invalid_citation_never_drops_the_finding(self, session):
        await _ensure_session(session, "ses-cwe-invalid")
        row = await findings_repo.create(
            session,
            {"session_id": "ses-cwe-invalid", "title": "Bogus citation", "severity": "low", "cwe": "CWE-9999"},
        )
        assert row is not None
        assert row.title == "Bogus citation"
        # The raw citation is kept so a report can surface it.
        assert row.cwe == "CWE-9999"

    async def test_non_string_unparseable_citation_is_stored_as_text(self, session):
        await _ensure_session(session, "ses-cwe-nonstr")
        row = await findings_repo.create(
            session,
            {"session_id": "ses-cwe-nonstr", "title": "List citation", "severity": "low", "cwe": [89]},
        )
        assert row is not None
        assert row.cwe == "[89]"

    async def test_finding_without_citation_is_still_recorded(self, session):
        await _ensure_session(session, "ses-cwe-none")
        row = await findings_repo.create(
            session, {"session_id": "ses-cwe-none", "title": "No citation", "severity": "info"}
        )
        assert row.cwe in (None, "")
        assert validate_cwe(row.cwe).valid is None

    async def test_invalid_citations_can_be_listed(self, session):
        await _ensure_session(session, "ses-cwe-list")
        await findings_repo.create(
            session, {"session_id": "ses-cwe-list", "title": "Bad one", "severity": "low", "cwe": "CWE-9999"}
        )
        await findings_repo.create(
            session, {"session_id": "ses-cwe-list", "title": "Good one", "severity": "low", "cwe": "CWE-89"}
        )
        bad = await findings_repo.list_invalid_cwe(session, "ses-cwe-list")
        assert [f.title for f in bad] == ["Bad one"]
        assert all(isinstance(f, Finding) for f in bad)
