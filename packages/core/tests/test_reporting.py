"""Unit tests for the report generators: the prose humanizer, the SARIF
exporter, and a smoke test of the PDF builder. All pure, no DB or infra."""

from types import SimpleNamespace

import pytest
from redcell_core.engine.reporting import pdf as pdf_mod
from redcell_core.engine.reporting.generate import build_json_export, select_report_findings
from redcell_core.engine.reporting.pdf import build_pdf
from redcell_core.engine.reporting.sarif import build_sarif
from redcell_core.engine.reporting.text import humanize
from reportlab.lib.units import mm

# ---- humanize: the style safety net (no em-dashes, smart quotes, ellipses) ----

def test_humanize_replaces_em_dash_with_comma():
    assert humanize("foo — bar") == "foo, bar"


def test_humanize_strips_every_typographic_tell():
    out = humanize("He said “hi” and ‘bye’… then left–fast•now")
    for ch in ("—", "–", "‘", "’", "“", "”", "…", "•"):
        assert ch not in out
    assert '"hi"' in out
    assert "'bye'" in out
    assert "..." in out


def test_humanize_handles_none_and_empty():
    assert humanize(None) == ""
    assert humanize("") == ""


def test_humanize_collapses_runs_of_spaces():
    assert humanize("a    b") == "a b"


# ---- report triage filter ----

def test_select_report_findings_excludes_dismissed():
    findings = [
        SimpleNamespace(id="a", status="verified"),
        SimpleNamespace(id="b", status="dismissed"),
        SimpleNamespace(id="c", status="candidate"),
    ]
    assert [f.id for f in select_report_findings(findings)] == ["a", "c"]


# ---- SARIF export ----

def _finding(**kw):
    base = dict(id="finding-1", title="SQL Injection", severity="critical", cvss=9.8,
                location="/api/search", cwe="CWE-89", status="verified")
    base.update(kw)
    return SimpleNamespace(**base)


def test_sarif_top_level_shape():
    doc = build_sarif([_finding()])
    assert doc["version"] == "2.1.0"
    assert doc["$schema"].endswith("sarif-2.1.0.json")
    driver = doc["runs"][0]["tool"]["driver"]
    assert driver["name"] == "REDCELL"
    assert len(doc["runs"][0]["results"]) == 1


def test_sarif_maps_severity_to_level():
    findings = [
        _finding(id="f-c", cwe=None, title="c", severity="critical"),
        _finding(id="f-h", cwe=None, title="h", severity="high"),
        _finding(id="f-m", cwe=None, title="m", severity="medium"),
        _finding(id="f-l", cwe=None, title="l", severity="low"),
        _finding(id="f-i", cwe=None, title="i", severity="info"),
        _finding(id="f-x", cwe=None, title="x", severity="bogus"),
    ]
    levels = {r["properties"]["severity"]: r["level"] for r in build_sarif(findings)["runs"][0]["results"]}
    assert levels["critical"] == "error"
    assert levels["high"] == "error"
    assert levels["medium"] == "warning"
    assert levels["low"] == "note"
    assert levels["info"] == "note"
    assert levels["bogus"] == "warning"  # unknown severity falls back to warning


def test_sarif_dedupes_rules_by_cwe():
    findings = [_finding(id="a", cwe="CWE-89"), _finding(id="b", cwe="CWE-89"),
                _finding(id="c", cwe="CWE-79")]
    doc = build_sarif(findings)
    assert len(doc["runs"][0]["tool"]["driver"]["rules"]) == 2  # CWE-89 collapses to one rule
    assert len(doc["runs"][0]["results"]) == 3


def test_sarif_falls_back_to_title_and_omits_an_empty_location():
    doc = build_sarif([_finding(cwe=None, title="Open Redirect", location="")])
    result = doc["runs"][0]["results"][0]
    assert result["ruleId"].startswith("RC-")
    assert result["locations"] == []
    rule = doc["runs"][0]["tool"]["driver"]["rules"][0]
    assert rule["properties"]["security-severity"] == "9.8"


# ---- PDF builder (smoke) ----

def _session():
    return SimpleNamespace(client="Acme", name="Acme Q3 Pentest",
                           targets=["https://acme.test"], scope=["*.acme.test"], roe="no DoS")


def _narrative(with_findings=True):
    n = {
        "executive_summary": "One high-severity issue was found.",
        "posture": "Overall posture is fair.",
        "overview": "We tested the public application.",
        "methodology": "OWASP-aligned black-box testing.",
        "recommendations": ["Fix the SQL injection first."],
    }
    if with_findings:
        n["findings"] = {"finding-1": {"impact": "Full database read.", "remediation": "Parameterize queries."}}
    return n


def _base_ctx(findings, narrative, **extra):
    ctx = {
        "title": "Acme Penetration Test",
        "company": "REDCELL",
        "classification": "CONFIDENTIAL",
        "report_id": "RPT-001",
        "generated_at": "2026-08-12T10:00:00Z",
        "contact": "ops@redcell.local",
        "session": _session(),
        "findings": findings,
        "narrative": narrative,
    }
    ctx.update(extra)
    return ctx


def test_build_pdf_produces_a_valid_pdf():
    finding = SimpleNamespace(
        id="finding-1", title="SQL Injection", severity="high", cvss=8.2,
        location="/api/search?q=", cwe="CWE-89", status="verified",
        evidence_request="GET /api/search?q=1", evidence_response="error: SQL syntax near '1'",
        remediation="Use parameterized queries.")
    ctx = _base_ctx(
        [finding], _narrative(),
        hosts=[SimpleNamespace(host="acme.test", ip="203.0.113.5", tech=["nginx"], source="target")],
        loot=[SimpleNamespace(kind="credential", label="admin", value="s3cret", source="dump")])
    data = build_pdf(ctx)
    assert isinstance(data, bytes)
    assert data[:5] == b"%PDF-"
    assert len(data) > 1000


def test_findings_index_shows_the_whole_finding_id_on_one_line():
    ids = ["RC-57d2e1ab", "RC-00000000", "RC-98765432"]
    findings = [SimpleNamespace(id=i, title="t", severity="high", cvss=None, status="open") for i in ids]
    table = pdf_mod._findings_index(pdf_mod._styles(), findings)
    table.wrap(170 * mm, 250 * mm)
    cells = [row[0][0] for row in table._cellvalues[1:]]
    assert [c.getPlainText() for c in cells] == ids
    assert all(len(c.blPara.lines) == 1 for c in cells)


def test_build_pdf_with_no_findings_still_renders():
    data = build_pdf(_base_ctx([], _narrative(with_findings=False)))
    assert data[:5] == b"%PDF-"
    assert len(data) > 1000


def test_pdf_and_json_name_the_runs_that_were_cut_short(monkeypatch):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    cut_short = [{"runId": "run-1", "name": "Full assessment", "reason": "Stopped at the budget limit",
                  "notDone": ["Test the login form"]}]
    build_pdf(_base_ctx([], _narrative(with_findings=False), cut_short=cut_short))
    start = shown.index("Incomplete Testing")
    assert shown[start + 1:start + 3] == ["Full assessment: Stopped at the budget limit.", "- Test the login form"]
    shown.clear()
    build_pdf(_base_ctx([], _narrative(with_findings=False)))
    assert "Incomplete Testing" not in shown
    export = build_json_export(report_ref="R", title="T", kind="network", generated_at="t", session=_session(),
                               findings=[], hosts=[], loot=[], intel_entities=[], narrative={}, cut_short=cut_short)
    assert export["cutShortRuns"] == cut_short


def test_build_pdf_escapes_html_in_evidence():
    html = ('Response Body:\nHTTP/1.1 200 OK\n'
            '<html><body><h1>Index of /images</h1>'
            '<img src="/icons/blank.gif" alt="[ICO]">'
            '<a href="?C=N;O=D">Name</a></body></html> a & b < c')
    finding = SimpleNamespace(
        id="finding-1", title="Directory listing enabled", severity="low", cvss=2.0,
        location="/images/", cwe=None, status="verified",
        evidence_request="GET /images/ HTTP/1.1", evidence_response=html,
        remediation="Disable autoindex.")
    data = build_pdf(_base_ctx([finding], _narrative(with_findings=False)))
    assert data[:5] == b"%PDF-"
    assert len(data) > 1000


@pytest.mark.parametrize("client", [None, "", "not set"])
def test_pdf_cover_drops_a_missing_client_and_contents_does_not_list_itself(monkeypatch, client):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append((text, style.name)) or paragraph(text, style))
    session = _session()
    session.client = client

    build_pdf(_base_ctx([], _narrative(with_findings=False), session=session))

    assert "Client" not in [text for text, _ in shown]
    assert dict(shown)["Contents"] not in ("H1", "H2")


def test_code_review_labels_verified_findings_as_confirmed_in_code(monkeypatch):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    finding = _finding(evidence_request="app.py:12", evidence_response="raw SQL", remediation="Parameterize.")
    build_pdf(_base_ctx([finding], _narrative(), kind="code"))
    assert shown.count("confirmed in code") == 2
    assert "verified" not in shown

    shown.clear()
    build_pdf(_base_ctx([finding], _narrative(), kind="network"))
    assert shown.count("verified") == 2
    assert "confirmed in code" not in shown


def test_narrative_prompt_does_not_ask_for_posture_twice():
    from redcell_core.engine.reporting.narrative import _SYSTEM

    assert "headline risk, and the overall security posture" not in _SYSTEM
    assert "without repeating the executive summary" in _SYSTEM
