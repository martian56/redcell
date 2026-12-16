"""Tests for recording findings whose CWE citation must be validated (issue #304)."""
import pytest

from redcell_core.cwe import validate_cwe
from redcell_core.models.finding import Finding
from redcell_core.repositories import findings as findings_repo


@pytest.fixture
async def session():
    from redcell_core.db import session_scope

    async with session_scope() as s:
        yield s


class TestRecordTimeValidation:
    async def test_valid_citation_is_normalized_on_record(self, session):
        row = await findings_repo.create(
            session,
            {"session_id": "ses-cwe", "title": "SQLi", "severity": "critical", "cwe": "cwe-89"},
        )
        assert row.cwe == "CWE-89"
        assert validate_cwe(row.cwe).valid is True

    async def test_invalid_citation_never_drops_the_finding(self, session):
        row = await findings_repo.create(
            session,
            {"session_id": "ses-cwe", "title": "Bogus citation", "severity": "low", "cwe": "CWE-9999"},
        )
        assert row is not None
        assert row.title == "Bogus citation"
        # The raw citation is kept so a report can surface it.
        assert row.cwe == "CWE-9999"

    async def test_finding_without_citation_is_still_recorded(self, session):
        row = await findings_repo.create(
            session, {"session_id": "ses-cwe", "title": "No citation", "severity": "info"}
        )
        assert row.cwe in (None, "")
        assert validate_cwe(row.cwe).valid is None

    async def test_invalid_citations_can_be_listed(self, session):
        await findings_repo.create(
            session, {"session_id": "ses-cwe", "title": "Bad one", "severity": "low", "cwe": "CWE-9999"}
        )
        await findings_repo.create(
            session, {"session_id": "ses-cwe", "title": "Good one", "severity": "low", "cwe": "CWE-89"}
        )
        bad = await findings_repo.list_invalid_cwe(session, "ses-cwe")
        assert [f.title for f in bad] == ["Bad one"]
        assert all(isinstance(f, Finding) for f in bad)
