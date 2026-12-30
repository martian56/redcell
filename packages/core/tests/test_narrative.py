"""Unit tests for narrative JSON parsing, retries, and fallback flags."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from redcell_core.engine.reporting import generate
from redcell_core.engine.reporting import narrative as nar_mod


class _FakeLlm:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[list[dict]] = []
        self.cfg = SimpleNamespace(provider="openai", model="gpt-test")

    async def complete(self, messages: list[dict]) -> dict:
        self.calls.append(messages)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return {"content": item}


def _session():
    return SimpleNamespace(id="sess-1", name="Demo", client="Acme", scope=[], targets=[], roe="", kind="network")


def _finding(fid: str = "f-1"):
    return SimpleNamespace(
        id=fid, title="SQLi", severity="high", cvss=8.0, cvss_vector=None, cwe="CWE-89",
        location="/login", status="verified", remediation="Use prepared statements.",
        evidence_request="", evidence_response="",
    )


def test_parse_narrative_accepts_findings_list():
    raw = json.dumps({
        "executive_summary": "Summary.",
        "findings": [{"id": "f-1", "impact": "Data leak.", "remediation": "Parameterize."}],
    })
    parsed = nar_mod._parse_narrative(raw)
    assert parsed is not None
    assert parsed["findings"] == {"f-1": {"impact": "Data leak.", "remediation": "Parameterize."}}


def test_parse_narrative_rejects_non_object_and_bad_fence():
    assert nar_mod._parse_narrative("[1, 2, 3]") is None
    assert nar_mod._parse_narrative("```json\nno braces here\n```") is None
    assert nar_mod._parse_narrative(json.dumps({"executive_summary": "S.", "findings": ["bad"]})) is None


def test_write_narrative_retries_once_after_bad_output(monkeypatch):
    async def noop(*_a, **_k):
        return None

    monkeypatch.setattr(nar_mod, "book_session_call", noop)
    good = json.dumps({
        "executive_summary": "Clean summary.",
        "findings": [{"finding_id": "f-1", "impact": "Bad.", "remediation": "Fix it."}],
    })
    llm = _FakeLlm(["not json", good])
    out = asyncio.run(nar_mod.write_narrative(llm, _session(), [_finding()], [], []))
    assert len(llm.calls) == 2
    assert out.get("fallback") is not True
    assert out["findings"]["f-1"]["impact"] == "Bad."


@pytest.fixture
def booked(monkeypatch):
    calls = []

    async def book(*args, **_kwargs):
        calls.append(args)

    monkeypatch.setattr(nar_mod, "book_session_call", book)
    return calls


def test_the_model_gets_the_most_severe_findings_when_a_session_has_more_than_it_can_take(booked):
    findings = []
    for fid, severity, cvss in [*((f"info-{i}", "info", 0.0) for i in range(58)),
                                ("high-7", "high", 7.0), ("high-9", "high", 9.0), ("crit", "critical", None)]:
        finding = _finding(fid)
        finding.severity, finding.cvss = severity, cvss
        findings.append(finding)
    llm = _FakeLlm([json.dumps({"executive_summary": "Summary.", "findings": {}})])

    asyncio.run(nar_mod.write_narrative(llm, _session(), findings, [], []))

    payload = json.loads(llm.calls[0][-1]["content"].removeprefix("Engagement data:\n"))
    ids = [f["id"] for f in payload["findings"]]
    assert len(ids) == 60
    assert ids[:3] == ["crit", "high-9", "high-7"]
    assert ids[3:] == [f"info-{i}" for i in range(57)]
    assert payload["counts"] == {"critical": 1, "high": 2, "medium": 0, "low": 0, "info": 58}


def _write(llm):
    return asyncio.run(nar_mod.write_narrative(llm, _session(), [_finding()], [], []))


@pytest.mark.parametrize("raw", ["{}", '{"executive_summary": " "}', '{"executive_summary": ["Summary."]}'])
def test_parse_narrative_rejects_an_answer_without_a_summary(raw):
    assert nar_mod._parse_narrative(raw) is None


def test_a_usable_first_answer_is_not_asked_for_again(booked):
    llm = _FakeLlm([json.dumps({"executive_summary": "Clean summary."})])
    out = _write(llm)
    assert len(llm.calls) == len(booked) == 1
    assert "fallback" not in out


@pytest.mark.parametrize("left_out", [{}, {"overview": " ", "methodology": None, "posture": ["Fair."]}])
def test_sections_the_model_leaves_out_get_the_standard_text(booked, left_out):
    session = _session()
    session.kind = "osint"
    llm = _FakeLlm([json.dumps({"executive_summary": "One issue was found.", "findings": {}, **left_out})])
    out = asyncio.run(nar_mod.write_narrative(llm, session, [], [], []))
    standard = nar_mod._fallback(session, [], reason=nar_mod.BAD_OUTPUT)
    assert out["executive_summary"] == "One issue was found."
    for section in ("overview", "methodology", "posture"):
        assert out[section].strip() and out[section] == standard[section]
    assert "passive OSINT" in out["methodology"]
    assert "fallback" not in out


def test_a_left_out_posture_keeps_the_standard_text_before_the_retest_note(booked):
    finding = _finding()
    finding.status, finding.retest_status = "fixed", "reproducible"
    llm = _FakeLlm([json.dumps({"executive_summary": "One issue was found.", "findings": {}})])
    out = asyncio.run(nar_mod.write_narrative(llm, _session(), [finding], [], []))
    assert out["posture"].startswith("Overall posture reflects")
    assert out["posture"].count("Security posture is not clear because") == 1


@pytest.mark.parametrize("kind", ["general", "code", "mobile", "osint"])
def test_the_standard_overview_only_claims_exploitation_for_network_sessions(kind):
    session = _session()
    network = nar_mod._fallback(session, [], reason=nar_mod.BAD_OUTPUT)
    session.kind = kind
    other = nar_mod._fallback(session, [], reason=nar_mod.BAD_OUTPUT)
    assert "exploitable conditions" in network["overview"]
    assert other["overview"].strip() and "exploitable conditions" not in other["overview"]


def test_sections_the_model_wrote_are_kept(booked):
    written = {"overview": "Own overview.", "methodology": "Own methodology.", "posture": "Own posture."}
    out = _write(_FakeLlm([json.dumps({"executive_summary": "S.", **written})]))
    assert {section: out[section] for section in written} == written


def test_a_model_answer_cannot_mark_itself_as_standard_text(booked):
    out = _write(_FakeLlm([json.dumps({"executive_summary": "S.", "fallback": True, "fallback_reason": "x"})]))
    assert not {"fallback", "fallback_reason", "fallback_detail"} & out.keys()
    assert generate.report_ready_body("R", out) == "R is ready to download."


def test_bad_output_is_retried_only_once_and_both_calls_are_booked(booked):
    llm = _FakeLlm(["not json", "still not json", "never asked for"])
    out = _write(llm)
    assert len(llm.calls) == len(booked) == 2
    assert out["fallback_reason"] == nar_mod.BAD_OUTPUT


def test_a_provider_error_is_not_retried(booked):
    llm = _FakeLlm([RuntimeError("provider down"), "never asked for"])
    out = _write(llm)
    assert len(llm.calls) == 1 and booked == []
    assert out["fallback_reason"] == nar_mod.MODEL_ERROR
    assert "provider down" in out["fallback_detail"]


def test_no_model_falls_back_without_a_call(booked):
    out = _write(None)
    assert booked == []
    assert out["fallback_reason"] == nar_mod.NO_MODEL


def test_the_notification_says_why_the_text_is_standard_and_what_to_do(booked):
    no_model = generate.report_ready_body("Q4 report", _write(None))
    assert no_model == (
        "Q4 report is ready, but its summary and advice are standard text because no model with a working "
        "API key is set up for this session. Add a key in Settings, then generate the report again."
    )
    failed = generate.report_ready_body(None, _write(_FakeLlm([RuntimeError("provider down")])))
    assert failed.startswith("A report is ready, but") and "provider down" in failed
    assert "pick another model" in generate.report_ready_body("R", _write(_FakeLlm(["bad", "bad"])))
    assert generate.report_ready_body("R", {"executive_summary": "S."}) == "R is ready to download."


def test_the_json_export_keeps_the_mark_but_not_the_provider_error(booked):
    narrative = _write(_FakeLlm([RuntimeError("provider down")]))
    session = _session()
    exported = generate.build_json_export(
        report_ref="RC-1", title="R", kind="network", generated_at="now", session=session,
        findings=[], hosts=[], loot=[], intel_entities=[], narrative=narrative,
    )
    assert exported["narrative"]["fallback"] is True
    assert "provider down" not in json.dumps(exported)
