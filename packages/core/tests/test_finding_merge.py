"""A run records one finding per weakness and merges restatements (issue #454)."""

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.run.executor import _finding_line
from redcell_core.engine.runner import LiveRunner
from redcell_core.finding_match import candidate, covers, families, is_rollup, matches, split_location
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo

HOST = "http://10.112.189.204:5000"


def _c(title, loc, cwe=None):
    return candidate(title, findings_repo.canonical_location(loc), cwe)


class TestFamilies:
    def test_jwt_titles_share_a_family(self):
        titles = [
            "JWT algorithm confusion (alg:none accepted) on /api/login",
            "JWT stored in client-readable cookie; role/credits trusted from token",
            "alg:none JWT accepted -> admin role + arbitrary credits",
        ]
        assert all("jwt" in families(t, None) for t in titles)

    def test_cwe_adds_its_family(self):
        assert families("Something odd", "CWE-89") == {"sqli"}

    def test_rollup_title(self):
        assert is_rollup("Consolidated: SQL injection, XSS, command injection and CSRF across the app")
        assert not is_rollup("SQL injection in search")

    def test_split_location(self):
        assert split_location("10.0.0.5:8080/a/b?x=1") == ("10.0.0.5:8080", "/a/b")
        assert split_location("/login") == ("", "/login")


class TestMatches:
    def test_jwt_restatements_on_one_app_match(self):
        a = _c("JWT algorithm confusion (alg:none accepted)", f"{HOST}/api/login", "CWE-347")
        b = _c("JWT stored in client-readable cookie; role/credits trusted from token", f"{HOST}/")
        c = _c("alg:none JWT accepted -> admin role + arbitrary credits", f"{HOST}/api/cart", "CWE-287")
        assert matches(b, a)
        assert matches(c, a)

    def test_different_weaknesses_on_one_endpoint_stay_apart(self):
        sqli = _c("SQL injection in id parameter", f"{HOST}/item?id=1", "CWE-89")
        xss = _c("Reflected XSS in id parameter", f"{HOST}/item?id=1", "CWE-79")
        assert not matches(xss, sqli)

    def test_same_weakness_on_different_endpoints_stays_apart(self):
        a = _c("SQL injection", f"{HOST}/search", "CWE-89")
        b = _c("SQL injection", f"{HOST}/login", "CWE-89")
        assert not matches(b, a)

    def test_same_weakness_same_endpoint_matches_across_titles(self):
        a = _c("Blind SQL injection in q", f"{HOST}/search?q=a")
        b = _c("SQLi (UNION based) on search", f"{HOST}/search/")
        assert matches(b, a)

    def test_conflicting_cwe_families_do_not_match(self):
        a = _c("Web shell upload leads to command execution", f"{HOST}/upload", "CWE-434")
        b = _c("Command injection via upload filename", f"{HOST}/upload", "CWE-78")
        assert not matches(b, a)

    def test_app_wide_family_needs_the_same_host(self):
        a = _c("CSRF on profile form", "http://10.0.0.5/profile")
        b = _c("CSRF on settings", "http://10.0.0.6/settings")
        assert not matches(b, a)

    def test_conflicting_cwe_beats_a_matching_title(self):
        a = _c("Input injection", f"{HOST}/run", "CWE-89")
        assert not matches(_c("Input injection!", f"{HOST}/run", "CWE-78"), a)

    def test_hostless_location_is_not_a_wildcard(self):
        a = _c("CSRF on profile", "http://10.0.0.5/profile")
        b = _c("CSRF on settings", "/settings")
        assert not matches(b, a)
        resolved = candidate("CSRF on settings", "/settings", None, "10.0.0.5")
        assert matches(resolved, a)

    def test_default_host_needs_exactly_one_target(self):
        assert findings_repo.default_host(["http://10.0.0.5/", "10.0.0.5"]) == "10.0.0.5"
        assert findings_repo.default_host(["http://10.0.0.5/", "http://10.0.0.6/"]) == ""
        assert findings_repo.default_host([]) == ""

    def test_endpoint_coverage_is_checked_at_the_endpoint(self):
        old = _c("SQL injection", f"{HOST}/search", "CWE-89")
        assert covers("sqli", split_location("10.112.189.204:5000/search"), old)
        assert not covers("sqli", split_location("10.112.189.204:5000/admin"), old)
        assert covers("sqli", split_location("10.112.189.204:5000"), old)
        jwt = _c("JWT alg none", f"{HOST}/api/login")
        assert covers("jwt", split_location("10.112.189.204:5000/other"), jwt)

    def test_unknown_weakness_needs_exact_cwe_or_title(self):
        a = _c("Verbose banner", f"{HOST}/", "CWE-200")
        assert matches(_c("Server banner leak", f"{HOST}/", "CWE-200"), a)
        assert not matches(_c("Server banner leak", f"{HOST}/", None), a)
        assert matches(_c("verbose  banner!", f"{HOST}/"), a)


def test_finding_line():
    assert _finding_line("t", {"recorded": False, "rollup": True, "covered_by": ["RC-1", "RC-2"]}) == (
        "t (not recorded, repeats RC-1, RC-2)")
    assert _finding_line("t", {"recorded": False, "duplicate": True, "id": "RC-3"}) == (
        "t (not recorded, already on record as RC-3)")
    assert _finding_line("t", {"recorded": False, "error": "x"}) == "t (not recorded)"
    assert _finding_line("t", {"id": "RC-1", "recorded": True}) == "RC-1 t"
    assert _finding_line("t", {"id": "RC-1", "merged": True}) == "t (merged into RC-1)"
    assert _finding_line("t", None) == "t"


@pytest.fixture
async def runner():
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "MergeT", "client": "C",
                                             "scope": ["10.112.189.204"], "targets": [HOST]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3"})
        sid, rid = ses.id, run.id
    r = LiveRunner(Bus("redis://127.0.0.1:1"), rid)
    await r.bus.connect()
    r.session_id = sid
    r.kind = "network"
    yield r
    from redcell_core.models import Finding
    from redcell_core.models import Run as _Run
    from redcell_core.models import Session as _Session
    from sqlalchemy import delete
    async with session_scope() as s:
        await s.execute(delete(Finding).where(Finding.session_id == sid))
        await s.execute(delete(_Run).where(_Run.session_id == sid))
        await s.execute(delete(_Session).where(_Session.id == sid))


async def _open(r):
    async with session_scope() as s:
        return await findings_repo.list_open(s, r.session_id)


@pytest.mark.asyncio
async def test_jwt_issue_is_recorded_once(runner):
    first = await runner._record_finding({
        "title": "JWT algorithm confusion (alg:none accepted)", "severity": "high", "cvss": 8.1,
        "location": f"{HOST}/api/login", "cwe": "CWE-347"})
    second = await runner._record_finding({
        "title": "JWT stored in client-readable cookie; role/credits trusted from token", "severity": "medium",
        "location": f"{HOST}/", "evidence": "document.cookie shows token=eyJ..."})
    third = await runner._record_finding({
        "title": "alg:none JWT accepted -> admin role + arbitrary credits", "severity": "critical", "cvss": 9.8,
        "location": f"{HOST}/api/cart", "evidence": "POST /api/cart with alg none token -> 200, credits 99999"})
    assert second["merged"] and second["merged_into"] == first["id"]
    assert third["merged"] and third["merged_into"] == first["id"]
    assert first["id"] in third["note"]
    rows = await _open(runner)
    assert len(rows) == 1
    row = rows[0]
    assert row.title == "JWT algorithm confusion (alg:none accepted)"
    assert (row.severity, row.cvss) == ("critical", 9.8)
    assert "document.cookie" in row.evidence_response and "credits 99999" in row.evidence_response


@pytest.mark.asyncio
async def test_different_issues_on_one_endpoint_are_kept(runner):
    a = await runner._record_finding({"title": "SQL injection in id", "severity": "critical",
                                      "location": f"{HOST}/item?id=1", "cwe": "CWE-89"})
    b = await runner._record_finding({"title": "Reflected XSS in id", "severity": "medium",
                                      "location": f"{HOST}/item?id=1", "cwe": "CWE-79"})
    assert a["id"] != b["id"] and not b.get("merged")
    assert len(await _open(runner)) == 2


@pytest.mark.asyncio
async def test_weaker_restatement_keeps_the_stronger_severity(runner):
    a = await runner._record_finding({"title": "Unauthenticated web shell", "severity": "critical", "cvss": 9.8,
                                      "location": f"{HOST}/uploads/shell.php", "cwe": "CWE-434"})
    b = await runner._record_finding({"title": "Webshell reachable at uploads", "severity": "high", "cvss": 8.0,
                                      "location": f"{HOST}/uploads/shell.php"})
    assert b["merged_into"] == a["id"]
    row = (await _open(runner))[0]
    assert (row.severity, row.cvss) == ("critical", 9.8)


@pytest.mark.asyncio
async def test_rollup_finding_is_refused(runner):
    ids = []
    for title, path, cwe in (("SQL injection", "/search", "CWE-89"), ("Reflected XSS", "/greet", "CWE-79"),
                             ("Command injection", "/ping", "CWE-78")):
        ids.append((await runner._record_finding({"title": title, "severity": "high",
                                                  "location": f"{HOST}{path}", "cwe": cwe}))["id"])
    res = await runner._record_finding({
        "title": "Consolidated: SQL injection, XSS and command injection across the app",
        "severity": "critical", "location": HOST})
    assert res["recorded"] is False and res["rollup"] is True
    assert sorted(res["covered_by"]) == sorted(ids)
    assert len(await _open(runner)) == 3


@pytest.mark.asyncio
async def test_finding_that_cites_other_ids_is_refused(runner):
    a = await runner._record_finding({"title": "Session cookie without HttpOnly", "severity": "low",
                                      "location": f"{HOST}/"})
    b = await runner._record_finding({"title": "Weak password policy", "severity": "medium",
                                      "location": f"{HOST}/register"})
    res = await runner._record_finding({"title": "Auth and session weaknesses", "severity": "high",
                                        "location": f"{HOST}/login",
                                        "remediation": f"Duplicates {a['id']} and {b['id']}; fix both."})
    assert res.get("rollup") and set(res["covered_by"]) == {a["id"], b["id"]}


@pytest.mark.asyncio
async def test_update_by_id(runner):
    a = await runner._record_finding({"title": "Directory listing", "severity": "low",
                                      "location": f"{HOST}/backup/"})
    res = await runner._record_finding({"id": a["id"], "title": "Directory listing exposes db dump",
                                        "severity": "high", "cvss": 7.5, "location": f"{HOST}/backup/old/",
                                        "remediation": "Disable autoindex",
                                        "evidence": "GET /backup/ lists site.sql"})
    assert res["merged_into"] == a["id"]
    row = (await _open(runner))[0]
    assert row.severity == "high" and "site.sql" in row.evidence_response
    assert row.title == "Directory listing exposes db dump" and row.location == f"{HOST}/backup/old/"
    assert row.remediation == "Disable autoindex"
    bad = await runner._record_finding({"id": "RC-ffffffff", "title": "x", "severity": "low", "location": "/"})
    assert bad["recorded"] is False and "error" in bad


@pytest.mark.asyncio
async def test_roster_lists_ids_and_titles(runner):
    a = await runner._record_finding({"title": "SQL injection", "severity": "high",
                                      "location": f"{HOST}/search", "cwe": "CWE-89"})
    roster = await runner._findings_roster()
    assert a["id"] in roster and "SQL injection" in roster and "with its id" in roster


@pytest.mark.asyncio
async def test_citing_ids_alone_is_not_a_rollup(runner):
    a = await runner._record_finding({"title": "SQL injection", "severity": "high",
                                      "location": f"{HOST}/search", "cwe": "CWE-89"})
    b = await runner._record_finding({"title": "Reflected XSS", "severity": "medium",
                                      "location": f"{HOST}/greet", "cwe": "CWE-79"})
    res = await runner._record_finding({"title": "SSRF in image fetcher", "severity": "high",
                                        "location": f"{HOST}/fetch", "cwe": "CWE-918",
                                        "evidence": f"Found while testing {a['id']} and {b['id']}"})
    assert res["recorded"] is True and not res.get("rollup") and not res.get("merged")
    assert len(await _open(runner)) == 3


@pytest.mark.asyncio
async def test_rollup_at_a_new_endpoint_is_recorded(runner):
    for title, cwe in (("SQL injection", "CWE-89"), ("Reflected XSS", "CWE-79"), ("Command injection", "CWE-78")):
        await runner._record_finding({"title": title, "severity": "high", "location": f"{HOST}/a", "cwe": cwe})
    res = await runner._record_finding({"title": "SQL injection, XSS and command injection in /b",
                                        "severity": "high", "location": f"{HOST}/b"})
    assert res["recorded"] is True and not res.get("rollup")


@pytest.mark.asyncio
async def test_exact_restatement_merges_a_stronger_rating_and_new_evidence(runner):
    args = {"title": "Stored XSS in comments", "severity": "medium", "cvss": 5.4,
            "location": f"{HOST}/comments", "cwe": "CWE-79"}
    a = await runner._record_finding(args)
    res = await runner._record_finding({**args, "cvss": 8.2, "severity": "high", "evidence": "admin session stolen"})
    assert res["merged_into"] == a["id"]
    row = (await _open(runner))[0]
    assert (row.severity, row.cvss) == ("high", 8.2) and "admin session stolen" in row.evidence_response
    again = await runner._record_finding({**args, "cvss": 8.2, "severity": "high", "evidence": "admin session stolen"})
    assert again["merged_into"] == a["id"]
    row = (await _open(runner))[0]
    assert row.evidence_response.count("admin session stolen") == 1


@pytest.mark.asyncio
async def test_dismissed_exact_restatement_is_still_refused(runner):
    args = {"title": "Banner", "severity": "info", "location": f"{HOST}/"}
    a = await runner._record_finding(args)
    async with session_scope() as s:
        await findings_repo.set_status(s, a["id"], "dismissed")
    res = await runner._record_finding(args)
    assert res == {"recorded": False, "duplicate": True, "id": a["id"]}


@pytest.mark.asyncio
async def test_merge_does_not_take_another_findings_traffic(runner):
    from redcell_core.repositories import proxy_entries as proxy_repo
    async with session_scope() as s:
        row = await proxy_repo.create_full(s, runner.session_id, {
            "method": "GET", "url": f"{HOST}/search?q='", "status": 500, "length": "1",
            "request_body": None, "response_body": "sql error", "content_type": None, "response_status": 500})
        entry_id = row.id
    a = await runner._record_finding({"title": "SQL injection", "severity": "high",
                                      "location": f"{HOST}/search", "cwe": "CWE-89"})
    async with session_scope() as s:
        assert [e.id for e in await proxy_repo.for_finding(s, a["id"])] == [entry_id]
    b = await runner._record_finding({"title": "CSRF on profile", "severity": "medium",
                                      "location": f"{HOST}/profile", "cwe": "CWE-352"})
    await runner._record_finding({"title": "CSRF again", "severity": "medium", "location": f"{HOST}/settings",
                                  "cwe": "CWE-352", "evidence": "no token"})
    async with session_scope() as s:
        assert [e.id for e in await proxy_repo.for_finding(s, a["id"])] == [entry_id]
        assert await proxy_repo.for_finding(s, b["id"]) == []
    from redcell_core.models import ProxyEntry
    from sqlalchemy import delete
    async with session_scope() as s:
        await s.execute(delete(ProxyEntry).where(ProxyEntry.session_id == runner.session_id))
