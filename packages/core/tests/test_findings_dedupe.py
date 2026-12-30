"""Deduping restated findings by asset+port location and CWE class (issue #329)."""

import pytest
from redcell_core.models.session import Session
from redcell_core.repositories import findings as findings_repo


@pytest.fixture
async def session():
    from redcell_core.db import session_scope

    async with session_scope() as s:
        yield s


async def _ensure_session(s, sid: str) -> None:
    if await s.get(Session, sid) is None:
        s.add(Session(id=sid, name="dedupe-test", client="pytest", created_at="2026-01-01T00:00:00"))
        await s.flush()


class TestCanonicalLocation:
    def test_loopback_aliases_collapse(self):
        c = findings_repo.canonical_location
        assert c("localhost:6379") == c("127.0.0.1:6379")
        assert c("http://localhost:8081/x/") == c("https://127.0.0.1:8081/x")
        assert c("[::1]:6379") == c("127.0.0.1:6379")
        assert c("::1") == "127.0.0.1"
        assert c("::1") == c("localhost") == c("127.0.0.1")
        assert c("::1/admin/") == c("http://localhost/admin")
        assert c("::1?at=12:34") == c("localhost?at=12:34") == "127.0.0.1?at=12:34"

    def test_colons_after_the_host_do_not_hide_a_loopback_alias(self):
        c = findings_repo.canonical_location
        assert c("http://localhost:8080?at=12:34") == "127.0.0.1:8080?at=12:34"
        assert c("localhost:8080#a:b") == "127.0.0.1:8080#a:b"
        assert c("localhost:8080 (header x: y)") == "127.0.0.1:8080 (header x: y)"

    def test_distinct_hosts_stay_distinct(self):
        c = findings_repo.canonical_location
        assert c("10.0.0.5:8080") != c("10.0.0.6:8080")
        assert c("localhost:6379") != c("localhost:6380")
        assert c("2001:db8::1") == "2001:db8::1"

    def test_blank_is_empty(self):
        assert findings_repo.canonical_location(None) == ""
        assert findings_repo.canonical_location("  ") == ""


class TestMaxSeverity:
    def test_higher_rank_wins(self):
        assert findings_repo.max_severity("high", "critical") == "critical"
        assert findings_repo.max_severity("critical", "high") == "critical"
        assert findings_repo.max_severity("low", "medium") == "medium"

    def test_handles_missing(self):
        assert findings_repo.max_severity(None, "high") == "high"
        assert findings_repo.max_severity("info", None) == "info"


class TestFindOpenDuplicate:
    async def test_same_location_and_cwe_is_a_duplicate(self, session):
        await _ensure_session(session, "ses-dd-1")
        a = await findings_repo.create(
            session,
            {"session_id": "ses-dd-1", "title": "Unauth controls on 8080", "severity": "high",
             "location": "10.0.0.5:8080/press", "cwe": "CWE-306"},
        )
        dup = await findings_repo.find_open_duplicate(session, "ses-dd-1", "10.0.0.5:8080/press", "cwe-306")
        assert dup is not None and dup.id == a.id

    async def test_loopback_alias_is_a_duplicate(self, session):
        await _ensure_session(session, "ses-dd-5")
        a = await findings_repo.create(
            session,
            {"session_id": "ses-dd-5", "title": "Unauth Redis on 6379", "severity": "high",
             "location": "localhost:6379", "cwe": "CWE-306"},
        )
        dup = await findings_repo.find_open_duplicate(session, "ses-dd-5", "127.0.0.1:6379", "CWE-306")
        assert dup is not None and dup.id == a.id

    async def test_different_cwe_is_not_a_duplicate(self, session):
        await _ensure_session(session, "ses-dd-2")
        await findings_repo.create(
            session,
            {"session_id": "ses-dd-2", "title": "A", "severity": "high",
             "location": "10.0.0.5:8080/press", "cwe": "CWE-306"},
        )
        assert await findings_repo.find_open_duplicate(session, "ses-dd-2", "10.0.0.5:8080/press", "CWE-89") is None

    async def test_missing_cwe_never_dedupes(self, session):
        await _ensure_session(session, "ses-dd-3")
        await findings_repo.create(
            session,
            {"session_id": "ses-dd-3", "title": "A", "severity": "high", "location": "10.0.0.5:8080/press"},
        )
        assert await findings_repo.find_open_duplicate(session, "ses-dd-3", "10.0.0.5:8080/press", None) is None

    async def test_dismissed_finding_is_not_reused(self, session):
        await _ensure_session(session, "ses-dd-4")
        a = await findings_repo.create(
            session,
            {"session_id": "ses-dd-4", "title": "A", "severity": "high",
             "location": "10.0.0.5:8080/press", "cwe": "CWE-306", "status": "dismissed"},
        )
        assert a.status == "dismissed"
        assert await findings_repo.find_open_duplicate(session, "ses-dd-4", "10.0.0.5:8080/press", "CWE-306") is None
