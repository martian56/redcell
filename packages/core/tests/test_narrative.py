"""Unit tests for narrative JSON parsing, retries, and fallback flags."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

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
    assert nar_mod._parse_narrative(json.dumps({"findings": ["bad"]})) is None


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


def test_write_narrative_marks_fallback_after_two_failures(monkeypatch):
    async def noop(*_a, **_k):
        return None

    monkeypatch.setattr(nar_mod, "book_session_call", noop)
    llm = _FakeLlm([RuntimeError("provider down"), RuntimeError("still down")])
    out = asyncio.run(nar_mod.write_narrative(llm, _session(), [_finding()], [], []))
    assert len(llm.calls) == 2
    assert out["fallback"] is True
    assert "still down" in out["fallback_reason"]
