"""An agent that reports a finding again must not undo what the operator changed (issue #608)."""

from types import SimpleNamespace

import pytest
from redcell_core.cvss import rate
from redcell_core.engine.run.recording import RecordingMixin
from redcell_core.repositories import finding_history as history_repo


class _Session:
    async def flush(self):
        return None


def _finding(**over):
    base = {
        "id": "RC-1", "title": "Weak session id", "severity": "info", "cvss": 0.0, "cvss_vector": None,
        "cwe": None, "location": "/login", "remediation": None, "references": [], "status": "candidate",
        "evidence_response": None,
    }
    return SimpleNamespace(**{**base, **over})


def _history(monkeypatch, *changes):
    async def rows(_s, _finding_id):
        return [SimpleNamespace(changes=c) for c in changes]

    monkeypatch.setattr(history_repo, "list_for_finding", rows)


async def _merge(target, args, correct=False):
    rating = rate(args.get("severity"), args.get("cvss"), args.get("cvss_vector"))
    return await RecordingMixin()._merge_finding(_Session(), target, args, rating, correct=correct)


@pytest.mark.asyncio
async def test_agent_keeps_the_rating_the_operator_set(monkeypatch):
    _history(monkeypatch, {"severity": {"from": "critical", "to": "info"}})
    target = _finding()
    kept = await _merge(target, {"title": "Weak session id", "severity": "critical", "cvss": 9.1,
                                 "evidence": "id=1, id=2"})
    assert (target.severity, target.cvss) == ("info", 0.0)
    assert (kept.severity, kept.cvss) == ("info", 0.0)
    assert "which the operator set" in kept.notes[0]
    assert "id=1, id=2" in target.evidence_response


@pytest.mark.asyncio
async def test_agent_keeps_the_text_the_operator_wrote_or_cleared(monkeypatch):
    _history(monkeypatch, {"title": {"from": "Old", "to": "Weak session id"}},
             {"remediation": {"from": "Old advice", "to": None}})
    target = _finding()
    await _merge(target, {"title": "Agent title", "severity": "info", "location": "/session",
                          "remediation": "Agent advice"}, correct=True)
    assert target.title == "Weak session id"
    assert target.remediation is None
    assert target.location == "/session"


@pytest.mark.asyncio
async def test_agent_still_updates_a_finding_nobody_edited(monkeypatch):
    _history(monkeypatch, {"status": {"from": "candidate", "to": "verified"}})
    target = _finding(severity="medium", cvss=5.0)
    await _merge(target, {"title": "Agent title", "severity": "critical", "cvss": 9.1,
                          "remediation": "Agent advice"}, correct=True)
    assert (target.severity, target.cvss) == ("critical", 9.1)
    assert (target.title, target.remediation) == ("Agent title", "Agent advice")
