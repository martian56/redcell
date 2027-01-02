from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core.engine import llm, usage
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import notifications as notifications_repo
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import settings as settings_repo
from worker import tasks


@pytest.mark.parametrize("reply,expected", [
    ("REPRODUCIBLE", "reproducible"),
    ("reproducible", "reproducible"),
    ("Reproducible", "reproducible"),
    ("FIXED", "fixed"),
    ("fixed", "fixed"),
    ("INCONCLUSIVE", "inconclusive"),
    ("inconclusive", "inconclusive"),
    ("**Fixed**: the parameter is escaped now.", "fixed"),
    ("Verdict: **Reproducible**\nDetails: cannot verify", "reproducible"),
    ("Verdict: FIXED", "fixed"),
    ("The issue is still REPRODUCIBLE.", "reproducible"),
    ("FIXED. The earlier REPRODUCIBLE finding no longer applies.", "fixed"),
    ("INCONCLUSIVE, it may be FIXED.", "inconclusive"),
    ("NOT REPRODUCIBLE", "inconclusive"),
    ("not reproducible", "inconclusive"),
    ("**NOT** REPRODUCIBLE", "inconclusive"),
    ("*not reproducible*", "inconclusive"),
    ("`NOT REPRODUCIBLE`", "inconclusive"),
    ("NOT-REPRODUCIBLE", "inconclusive"),
    ("not\nreproducible", "inconclusive"),
    ("is not\n  reproducible", "inconclusive"),
    ("It has not been successfully and completely fixed.", "inconclusive"),
    ("It is no longer reproducible.", "inconclusive"),
    ("It isn't fixed.", "inconclusive"),
    ("Non-reproducible", "inconclusive"),
    ("non\u2011reproducible", "inconclusive"),
    ("non\u2013reproducible", "inconclusive"),
    ("nonreproducible", "inconclusive"),
    ("non\nreproducible", "inconclusive"),
    ("Neither fixed nor reproducible.", "inconclusive"),
    ("Neither reproducible nor fixed.", "inconclusive"),
    ("Unable to confirm if it is reproducible.", "inconclusive"),
    ("Fixed? No", "inconclusive"),
    ("Reproducible?", "inconclusive"),
    ("No change in behaviour was seen. FIXED", "fixed"),
    ("No issue was found\nFIXED", "fixed"),
    ("This is not yet\nfixed.", "inconclusive"),
    ("cannot be\nconsidered fixed", "inconclusive"),
    ('{"verdict":"not yet\\nfixed"}', "inconclusive"),
    ("Whether it is fixed cannot be determined", "inconclusive"),
    ("Unclear if reproducible", "inconclusive"),
    ("If the patch was applied, it is fixed.", "inconclusive"),
    ("It is unknown whether this is fixed.", "inconclusive"),
    ("REPRODUCIBLE - the evidence shows no authentication", "reproducible"),
    ("FIXED: no longer vulnerable", "fixed"),
    ("FIXED: the payload is not reflected any more", "fixed"),
    ("REPRODUCIBLE, the server cannot verify the signature", "reproducible"),
    ("REPRODUCIBLE: it is not patched", "reproducible"),
    ("REPRODUCIBLE. I cannot verify the patch level", "reproducible"),
    ("FIXED cannot be confirmed", "inconclusive"),
    ("FIXED, but I can't verify it", "inconclusive"),
    ("FIXED (not verified)", "inconclusive"),
    ("FIXED is unlikely", "inconclusive"),
    ("FIXED, cannot verify it", "inconclusive"),
    ("FIXED - it cannot be verified", "inconclusive"),
    ("FIXED, but I am not sure", "inconclusive"),
    ("REPRODUCIBLE: it cannot verify signatures, so it accepts forged tokens.", "reproducible"),
    ("REPRODUCIBLE: cannot verify signatures", "reproducible"),
    ("The May release is FIXED.", "fixed"),
    ("It may remain reproducible.", "inconclusive"),
    ("This may turn out to be fixed.", "inconclusive"),
    ("FIXED, but cannot confirm the fix.", "inconclusive"),
    ("FIXED, if the patch was deployed.", "inconclusive"),
    ("FIXED only if the patch was deployed.", "inconclusive"),
    ("REPRODUCIBLE if the server is unchanged.", "inconclusive"),
    ("REPRODUCIBLE: if an attacker sends a quote, the query fails", "reproducible"),
    ('{"status": "_FIXED_", "result": "reproducible"}', "fixed"),
    ('{"result": "_FIXED_"}', "fixed"),
    ("Likely fixed, cannot verify", "inconclusive"),
    ("It may be fixed", "inconclusive"),
    ("It appears to be fixed", "inconclusive"),
    ("Reproducible is not something I can claim", "inconclusive"),
    ("This is not yet\nFIXED", "inconclusive"),
    ('{"status":"ok"} is now returned instead of the SQL error. Verdict: FIXED.', "fixed"),
    ('{"a": ' + "9" * 5000 + "}", "inconclusive"),
    ('{"a":' * 2000 + "1" + "}" * 2000, "inconclusive"),
    ('{"verdict": "NOT REPRODUCIBLE"}', "inconclusive"),
    ('{"verdict": "FIXED", "analysis": {"summary": "Previously reproducible"}}', "fixed"),
    ('{"status": "reproducible", "notes": "still leaks rows"}', "reproducible"),
    ('{"result": "fixed"}', "fixed"),
    ('{"verdict": "INCONCLUSIVE", "status": "reproducible"}', "inconclusive"),
    ('{"verdict": "open", "analysis": {"summary": "was reproducible"}}', "inconclusive"),
    ('{"analysis": {"summary": "Review the DVWA source code for /vulnerabilities/sqli/ - reproducible"}}', "inconclusive"),
    ('**:{"analysis":{"summary":"Review the DVWA source code for /vulnerabilities/sqli/ - reproducible"}}', "inconclusive"),
    ('**:{"analysis":{"summary":"Review the DVWA source code for /vulnerabilities/sqli/ - reproducible"', "inconclusive"),
    ('```json\n{"verdict": "NOT REPRODUCIBLE", "reason": "escaped"}\n```', "inconclusive"),
    ('```json\n{"verdict": "FIXED"}\n```', "fixed"),
    ('```json\n{"analysis": {"summary": "was reproducible"}}\n```', "inconclusive"),
    ('INCONCLUSIVE **:{"analysis":{"summary":"Review the source code', "inconclusive"),
    ('FIXED. The endpoint now returns {"status": "ok"} instead of leaking data.', "fixed"),
    ('{"analysis":{"summary":"Previously reproducible"}}\nINCONCLUSIVE: current state cannot be determined.', "inconclusive"),
    ('```json\n{"analysis": {"summary": "was reproducible"}}\n```\nFIXED', "fixed"),
    ('{"verdict": "FIXED"}\nIt was reproducible before.', "fixed"),
    ("unreproducible", "inconclusive"),
    ("no verdict", "inconclusive"),
    ("", "inconclusive"),
    ("   ", "inconclusive"),
])
def test_verdict_parsing(reply: str, expected: str) -> None:
    assert tasks._verdict(reply) == expected


def test_retest_body_is_plain_and_discloses_no_target_contact() -> None:
    assert set(tasks.RETEST_BODY) == {"reproducible", "fixed", "inconclusive"}
    for status, body in tasks.RETEST_BODY.items():
        assert body
        assert "{" not in body
        assert "**" not in body
        assert "target" in body.lower(), status


def test_retest_prompt_carries_session_kind_and_verification_method() -> None:
    finding = SimpleNamespace(
        title="SQL injection",
        location="/vulnerabilities/sqli/",
        verification_method="sql_error",
        evidence_request="GET /vulnerabilities/sqli/?id=1'",
        evidence_response="You have an error in your SQL syntax",
    )
    network_prompt = tasks._retest_prompt(finding, SimpleNamespace(kind="network"))
    assert "vulnerability: SQL injection at /vulnerabilities/sqli/." in network_prompt
    assert "Session type: Network (network)." in network_prompt
    assert "a Network session, not a source-code review" in network_prompt
    assert "How it was confirmed: sql_error." in network_prompt
    assert "Evidence request: GET /vulnerabilities/sqli/?id=1'." in network_prompt
    assert "Evidence response: You have an error in your SQL syntax." in network_prompt
    assert "no tools" in network_prompt
    assert "cannot contact the target" in network_prompt
    assert "not JSON" in network_prompt
    assert "Reproduce it and confirm" not in network_prompt


def test_retest_prompt_handles_code_osint_and_unknown_kinds() -> None:
    finding = SimpleNamespace(
        title="Hardcoded key",
        location="src/config.py:12",
        verification_method=None,
        evidence_request=None,
        evidence_response=None,
    )
    code_prompt = tasks._retest_prompt(finding, SimpleNamespace(kind="code"))
    assert "Session type: Code review (code)." in code_prompt
    assert "source-code review, not a live network target" in code_prompt
    assert "How it was confirmed" not in code_prompt
    assert "Evidence request: N/A." in code_prompt
    assert "Evidence response: N/A." in code_prompt

    osint_prompt = tasks._retest_prompt(finding, SimpleNamespace(kind="osint"))
    assert "Session type: OSINT (osint)." in osint_prompt
    assert "an OSINT session, not a source-code review" in osint_prompt

    unknown_prompt = tasks._retest_prompt(finding, SimpleNamespace(kind=None))
    assert "Session type: General (general)." in unknown_prompt
    assert "a General session, not a source-code review" in unknown_prompt


@pytest.mark.parametrize("reply,expected_status", [
    ('**:{"analysis":{"summary":"Review the DVWA source code for /vulnerabilities/sqli/ - reproducible"}}', "inconclusive"),
    ("NOT REPRODUCIBLE", "inconclusive"),
    ("FIXED", "fixed"),
])
async def test_retest_saves_parsed_verdict_and_clean_notification(
    monkeypatch: pytest.MonkeyPatch,
    reply: str,
    expected_status: str,
) -> None:
    finding = SimpleNamespace(
        id="F-1",
        session_id="S-1",
        run_id="R-1",
        title="SQL injection",
        location="/vulnerabilities/sqli/",
        verification_method="sql_error",
        evidence_request="GET /vulnerabilities/sqli/?id=1'",
        evidence_response="SQL syntax error",
        retest_status=None,
    )
    session = SimpleNamespace(id="S-1", kind="network", provider="moonshot", model="kimi-k3")
    saved: list[tuple[str, str, str]] = []
    notes: list[dict[str, str]] = []
    prompts: list[str] = []

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def get_finding(s, fid):
        return finding

    async def lock_finding(s, fid):
        return finding

    async def set_retest(s, fid, status, evidence):
        saved.append((fid, status, evidence))
        finding.retest_status = status

    async def get_session(s, sid):
        return session

    async def get_settings(s):
        return SimpleNamespace(llm={})

    async def get_secret(s, provider):
        return "sk-test", None

    async def notify(s, *, kind, title, body, link):
        notes.append({"kind": kind, "title": title, "body": body, "link": link})

    async def complete(self, messages, tools=None, tool_choice="auto"):
        prompts.append(messages[0]["content"])
        return {"content": reply}

    async def book_call(*args, **kwargs):
        return None

    monkeypatch.setattr(tasks, "session_scope", fake_scope)
    monkeypatch.setattr(findings_repo, "get", get_finding)
    monkeypatch.setattr(findings_repo, "lock", lock_finding)
    monkeypatch.setattr(findings_repo, "set_retest", set_retest)
    monkeypatch.setattr(sessions_repo, "get", get_session)
    monkeypatch.setattr(settings_repo, "get", get_settings)
    monkeypatch.setattr(creds_repo, "get_secret", get_secret)
    monkeypatch.setattr(notifications_repo, "notify", notify)
    monkeypatch.setattr(llm.LlmClient, "complete", complete)
    monkeypatch.setattr(usage, "book_session_call", book_call)

    result = await tasks._retest("F-1", announce=True)

    assert result == tasks.RetestResult(expected_status)
    assert len(prompts) == 1
    assert "Session type: Network (network)." in prompts[0]
    assert "How it was confirmed: sql_error." in prompts[0]
    assert "cannot contact the target" in prompts[0]
    assert saved == [("F-1", expected_status, reply)]
    assert notes == [{
        "kind": "finding",
        "title": f"Retest {expected_status}: SQL injection",
        "body": tasks.RETEST_BODY[expected_status],
        "link": "findings?session=S-1&finding=F-1",
    }]
