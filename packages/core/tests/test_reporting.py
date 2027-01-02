"""Unit tests for the report generators: the prose humanizer, the SARIF
exporter, and a smoke test of the PDF builder. All pure, no DB or infra."""

import base64
import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from redcell_core.engine.reporting import narrative as narrative_mod
from redcell_core.engine.reporting import pdf as pdf_mod
from redcell_core.engine.reporting.generate import build_json_export, reviewed_files, select_report_findings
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
        hosts=[SimpleNamespace(host="acme.test", ip="203.0.113.5", tech=["nginx"], source="target",
                               ports=[{"port": 80, "service": "http"}])],
        loot=[SimpleNamespace(kind="credential", label="admin", value="s3cret", source="dump")])
    data = build_pdf(ctx)
    assert isinstance(data, bytes)
    assert data[:5] == b"%PDF-"
    assert len(data) > 1000


def _hosts():
    return [
        SimpleNamespace(host="a.b", ip="1.1.1.1", tech=[], source="nmap", ports=[
            {"port": 443, "service": "https", "version": "nginx 1.18.0"}, {"port": 22, "service": "ssh"}]),
        SimpleNamespace(host="c.d", ip=None, tech=["Kong"], source="target", ports=[]),
        SimpleNamespace(host="e.f", ip="2.2.2.2", tech=[], source="", ports=[{"port": n} for n in range(1, 31)]),
    ]


def test_pdf_attack_surface_lists_the_open_ports_of_each_host(monkeypatch):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))

    data = build_pdf(_base_ctx([], _narrative(with_findings=False), hosts=_hosts()))

    assert data[:5] == b"%PDF-"
    assert "Ports" in shown
    assert "443 https (nginx 1.18.0)\n22 ssh" in shown
    assert shown.count("-") >= 1
    many = next(t for t in shown if t.startswith("1\n2\n3\n"))
    assert many.count("\n") == 20 and many.endswith("20\nand 10 more")
    assert "21" not in many.split("\n")


@pytest.mark.parametrize("version", ["Apache httpd 2.4.41 OpenSSL " * 3, "W" * 85, "banner\n" * 40])
def test_pdf_builds_when_twenty_ports_have_long_versions(version):
    ports = [{"port": 60000 + n, "service": "http", "version": version} for n in range(20)]
    host = SimpleNamespace(host="a.b", ip="1.1.1.1", tech=[], source="nmap", ports=ports)

    lines = pdf_mod._ports_text(ports).split("\n")

    assert len(lines) == 20
    assert all(len(line) <= 45 and line.endswith("...") for line in lines)
    assert build_pdf(_base_ctx([], _narrative(with_findings=False), hosts=[host]))[:5] == b"%PDF-"


def test_ports_text_keeps_port_zero_and_skips_empty_values():
    ports = [{"port": 0, "service": "http"}, {"port": 22, "service": ""}, {"port": 80, "service": None}]
    assert pdf_mod._ports_text(ports) == "0 http\n22\n80"


def test_json_export_lists_the_ports_of_each_host():
    export = build_json_export(report_ref="R", title="T", kind="network", generated_at="t", session=_session(),
                               findings=[], hosts=_hosts(), loot=[], intel_entities=[], narrative={})
    assert export["hosts"][0] == {"host": "a.b", "ip": "1.1.1.1", "tech": [], "ports": [
        {"port": 443, "service": "https", "version": "nginx 1.18.0"}, {"port": 22, "service": "ssh"}]}
    assert export["hosts"][1]["ports"] == []
    assert len(export["hosts"][2]["ports"]) == 30


def test_findings_index_shows_the_whole_finding_id_on_one_line():
    ids = ["RC-57d2e1ab", "RC-00000000", "RC-98765432", "RC-57d2e1ab98765432", "RC-" + "0" * 16]
    findings = [SimpleNamespace(id=i, title="t", severity="high", cvss=None, status="open") for i in ids]
    table = pdf_mod._findings_index(pdf_mod._styles(), findings)
    table.wrap(170 * mm, 250 * mm)
    cells = [row[0][0] for row in table._cellvalues[1:]]
    assert [c.getPlainText() for c in cells] == ids
    assert all(len(c.blPara.lines) == 1 for c in cells)


def test_build_pdf_with_no_findings_still_renders(monkeypatch):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))

    data = build_pdf(_base_ctx([], _narrative(with_findings=False)))

    assert data[:5] == b"%PDF-"
    assert len(data) > 1000
    assert "No findings were recorded for this engagement." in shown
    assert "Detailed Findings" not in shown

    finding = _finding(remediation=None, evidence_request=None, evidence_response=None)
    build_pdf(_base_ctx([finding], _narrative()))
    assert "Detailed Findings" in shown


@pytest.mark.parametrize("count, cover", [
    (2, "host000.example.com, host001.example.com"),
    (5, "host000.example.com, host001.example.com, host002.example.com, host003.example.com, host004.example.com"),
    (300, "host000.example.com, host001.example.com, host002.example.com, host003.example.com, "
          "host004.example.com and 295 more"),
])
def test_pdf_cover_lists_a_few_targets_and_the_scope_lists_them_all(monkeypatch, count, cover):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    session = _session()
    session.targets = [f"host{i:03d}.example.com" for i in range(count)]

    data = build_pdf(_base_ctx([], _narrative(with_findings=False), session=session))

    assert data[:5] == b"%PDF-"
    assert cover in shown
    assert "Targets: " + ", ".join(session.targets) in shown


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


# ---- issue #608: description, fixed, and accepted_risk reporting support ----

def test_select_report_findings_keeps_fixed_and_accepted_risk():
    findings = [
        SimpleNamespace(id="a", status="verified"),
        SimpleNamespace(id="b", status="dismissed"),
        SimpleNamespace(id="c", status="candidate"),
        SimpleNamespace(id="d", status="fixed"),
        SimpleNamespace(id="e", status="accepted_risk"),
    ]
    assert [f.id for f in select_report_findings(findings)] == ["a", "c", "d", "e"]


def test_json_export_includes_description_and_distinct_status_counts():
    findings = [
        SimpleNamespace(
            id="f-1", title="Fixed SQLi", severity="high", cvss=8.0,
            location="/a", cwe="CWE-89", status="fixed",
            description="Patched parameterized query.",
            remediation="Done.", evidence_request=None, evidence_response=None,
        ),
        SimpleNamespace(
            id="f-2", title="Accepted Banner", severity="low", cvss=2.0,
            location="/b", cwe=None, status="accepted_risk",
            description=None,
            remediation=None, evidence_request=None, evidence_response=None,
        ),
    ]
    export = build_json_export(
        report_ref="R", title="T", kind="network", generated_at="2026-12-29T00:00:00Z",
        session=_session(), findings=findings, hosts=[], loot=[], intel_entities=[], narrative={},
    )
    by_id = {f["id"]: f for f in export["findings"]}
    assert by_id["f-1"]["status"] == "fixed"
    assert by_id["f-1"]["description"] == "Patched parameterized query."
    assert by_id["f-2"]["status"] == "accepted_risk"
    assert by_id["f-2"]["description"] is None
    assert export["counts"]["byStatus"] == {"fixed": 1, "accepted_risk": 1}


def test_sarif_preserves_new_statuses_and_description():
    findings = [
        _finding(id="f-open", status="verified"),
        _finding(id="f-fixed", status="fixed", description="Patched in v2.1."),
        _finding(id="f-fixed-retest", status="fixed", retest_status="fixed"),
        _finding(id="f-fixed-repro", status="fixed", retest_status="reproducible"),
        _finding(id="f-acc", status="accepted_risk"),
    ]
    results = {r["properties"]["findingId"]: r for r in build_sarif(findings)["runs"][0]["results"]}
    assert results["f-open"]["level"] == "error"
    assert "kind" not in results["f-open"]
    assert results["f-open"]["suppressions"] == []

    assert results["f-fixed"]["properties"]["status"] == "fixed"
    assert results["f-fixed"]["properties"]["description"] == "Patched in v2.1."
    assert results["f-fixed"]["kind"] == "pass"
    assert results["f-fixed"]["level"] == "none"
    assert results["f-fixed"]["suppressions"] == []

    assert results["f-fixed-retest"]["kind"] == "pass"
    assert results["f-fixed-retest"]["level"] == "none"

    assert results["f-fixed-repro"]["level"] == "error"
    assert "kind" not in results["f-fixed-repro"]
    assert results["f-fixed-repro"]["suppressions"] == []
    assert results["f-fixed-repro"]["properties"]["retestConflict"] is True

    assert results["f-acc"]["properties"]["status"] == "accepted_risk"
    assert "description" not in results["f-acc"]["properties"]
    assert results["f-acc"]["level"] == "error"
    assert "kind" not in results["f-acc"]
    assert results["f-acc"]["suppressions"] == [{"kind": "external", "status": "accepted"}]


def test_pdf_renders_description_and_readable_statuses(monkeypatch):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    findings = [
        SimpleNamespace(
            id="f-1", title="Fixed XSS", severity="medium", cvss=5.4,
            location="/search", cwe="CWE-79", status="fixed",
            description="Reflected input <script>alert(1)</script> fixed.",
            evidence_request=None, evidence_response=None, remediation="Encode output.",
        ),
        SimpleNamespace(
            id="f-2", title="Accepted Info", severity="info", cvss=0.0,
            location="/version", cwe=None, status="accepted_risk",
            description=None,
            evidence_request=None, evidence_response=None, remediation=None,
        ),
    ]
    data = build_pdf(_base_ctx(findings, _narrative(with_findings=False)))
    assert data[:5] == b"%PDF-"
    assert "Description" in shown
    assert "Reflected input <script>alert(1)</script> fixed." in shown
    assert "Fixed" in shown
    assert "Accepted Risk" in shown


def test_narrative_brief_includes_description_and_handles_missing():
    f_with = _finding(id="f-1", status="fixed", description="Detailed description.", remediation=None,
                      evidence_request=None, evidence_response=None)
    f_without = _finding(id="f-2", status="accepted_risk", remediation=None,
                         evidence_request=None, evidence_response=None)
    brief_with = narrative_mod._finding_brief(f_with)
    brief_without = narrative_mod._finding_brief(f_without)
    assert brief_with["description"] == "Detailed description."
    assert brief_with["status"] == "fixed"
    assert brief_without["description"] == ""
    assert brief_without["status"] == "accepted_risk"
    sess = _session()
    sess.kind = "network"
    fallback = narrative_mod._fallback(sess, [f_with, f_without], reason=narrative_mod.NO_MODEL)
    assert "f-1" in fallback["findings"] and "f-2" in fallback["findings"]


@pytest.mark.asyncio
async def test_narrative_fallback_distinguishes_fixed_and_unresolved_findings():
    sess = _session()
    sess.kind = "network"
    fixed_crit = _finding(
        id="f-fixed", title="Fixed SQLi", severity="critical", status="fixed",
        remediation="Parameterize queries.", evidence_request=None, evidence_response=None,
    )
    open_med = _finding(
        id="f-open", title="Open CSRF", severity="medium", status="verified",
        remediation="Add CSRF token.", evidence_request=None, evidence_response=None,
    )

    only_fixed = narrative_mod._fallback(sess, [fixed_crit], reason=narrative_mod.NO_MODEL)
    assert "marked as fixed" in only_fixed["executive_summary"]
    assert "No outstanding remediation" in only_fixed["recommendations"][0]
    assert "marked as fixed" in only_fixed["findings"]["f-fixed"]["remediation"]

    mixed = narrative_mod._fallback(sess, [fixed_crit, open_med], reason=narrative_mod.NO_MODEL)
    assert "1 fixed, 1 unresolved" in mixed["executive_summary"]
    assert "0 unresolved critical" in mixed["executive_summary"]
    assert "marked as fixed" in mixed["findings"]["f-fixed"]["remediation"]
    assert mixed["findings"]["f-open"]["remediation"] == "Add CSRF token."

    class FailingLlm:
        cfg = SimpleNamespace(provider="fake", model="fake-1")

        async def complete(self, _messages):
            raise RuntimeError("provider unavailable")

    from_failure = await narrative_mod.write_narrative(FailingLlm(), sess, [fixed_crit], [], [])
    assert "marked as fixed" in from_failure["executive_summary"]
    assert "marked as fixed" in from_failure["findings"]["f-fixed"]["remediation"]


def test_narrative_fallback_keeps_accepted_risk_apart_from_unresolved():
    sess = _session()
    sess.kind = "network"
    accepted = _finding(id="f-acc", severity="critical", status="accepted_risk", remediation=None,
                        evidence_request=None, evidence_response=None)
    fixed = _finding(id="f-fixed", severity="high", status="fixed",
                     evidence_request=None, evidence_response=None)

    only_accepted = narrative_mod._fallback(sess, [accepted], reason=narrative_mod.NO_MODEL)
    assert "1 accepted risk, 0 unresolved" in only_accepted["executive_summary"]
    assert "0 unresolved critical" in only_accepted["executive_summary"]
    assert not any("Prioritize" in r or "unresolved" in r for r in only_accepted["recommendations"])
    assert "risk was accepted" in only_accepted["findings"]["f-acc"]["remediation"]

    mixed = narrative_mod._fallback(sess, [accepted, fixed], reason=narrative_mod.NO_MODEL)
    assert "1 fixed, 1 accepted risk, 0 unresolved" in mixed["executive_summary"]
    assert "All 1 recorded findings" not in mixed["executive_summary"]


def test_narrative_fallback_without_findings_has_no_unresolved_recommendations():
    sess = _session()
    sess.kind = "network"
    fallback = narrative_mod._fallback(sess, [], reason=narrative_mod.NO_MODEL)
    assert fallback["recommendations"] == []
    assert not any("unresolved" in r for r in fallback["recommendations"])

    open_finding = _finding(remediation="Parameterize queries.")
    with_open = narrative_mod._fallback(sess, [open_finding], reason=narrative_mod.NO_MODEL)
    assert any("unresolved" in r for r in with_open["recommendations"])


def test_reports_surface_reproducible_retest_conflict_on_fixed_finding(monkeypatch):
    sess = _session()
    sess.kind = "network"
    f = SimpleNamespace(
        id="f-repro", title="SQLi Repro", severity="critical", cvss=9.8,
        location="/search", cwe="CWE-89", status="fixed",
        retest_status="reproducible", retest_at="2026-12-29T12:00:00Z",
        description="Still reproduces after patch.",
        remediation="Parameterize the query.",
        evidence_request=None, evidence_response=None,
    )

    brief = narrative_mod._finding_brief(f)
    assert brief["retest_status"] == "reproducible"

    fallback = narrative_mod._fallback(sess, [f], reason=narrative_mod.NO_MODEL)
    assert "1 unresolved critical" in fallback["executive_summary"]
    assert "still reproduced on retest" in fallback["executive_summary"]
    assert "conflict requiring operator attention" in fallback["executive_summary"]
    assert "still reproduced this issue" in fallback["findings"]["f-repro"]["remediation"]
    assert "conflict requiring operator attention" in fallback["findings"]["f-repro"]["remediation"]

    export = build_json_export(
        report_ref="R", title="T", kind="network", generated_at="2026-12-29T12:00:00Z",
        session=sess, findings=[f], hosts=[], loot=[], intel_entities=[], narrative=fallback,
    )
    assert export["findings"][0]["status"] == "fixed"
    assert export["findings"][0]["retestStatus"] == "reproducible"
    assert export["findings"][0]["retestAt"] == "2026-12-29T12:00:00Z"

    sarif_props = build_sarif([f])["runs"][0]["results"][0]["properties"]
    assert sarif_props["status"] == "fixed"
    assert sarif_props["retestStatus"] == "reproducible"
    assert sarif_props["retestAt"] == "2026-12-29T12:00:00Z"
    assert sarif_props["retestConflict"] is True

    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    data = build_pdf(_base_ctx([f], fallback, session=sess))
    assert data[:5] == b"%PDF-"
    assert "Retest" in shown
    assert "Reproducible (conflicts with Fixed status)" in shown


@pytest.mark.asyncio
async def test_narrative_llm_prompt_distinguishes_status_and_retest_conflict(monkeypatch):
    import json

    sess = _session()
    sess.id = "sess-1"
    sess.kind = "network"
    conflicted = SimpleNamespace(
        id="f-repro", title="SQLi Repro", severity="critical", cvss=9.8,
        location="/search", cwe="CWE-89", status="fixed",
        retest_status="reproducible", retest_at="2026-12-29T12:00:00Z",
        description="Still reproduces after patch.",
        remediation="Parameterize the query.",
        evidence_request=None, evidence_response=None,
    )
    resolved = SimpleNamespace(
        id="f-fixed", title="Fixed XSS", severity="medium", cvss=5.4,
        location="/profile", cwe="CWE-79", status="fixed",
        retest_status="fixed", retest_at="2026-12-29T12:00:00Z",
        description="Verified patched.",
        remediation="Encode output.",
        evidence_request=None, evidence_response=None,
    )
    captured = {}

    class FakeLlm:
        cfg = SimpleNamespace(provider="fake", model="fake-1")

        async def complete(self, messages):
            captured["messages"] = messages
            return {
                "content": json.dumps({
                    "executive_summary": "Summary.",
                    "overview": "Overview.",
                    "methodology": "Methodology.",
                    "posture": "Posture.",
                    "recommendations": ["Review conflict."],
                    "findings": {
                        "f-repro": {"impact": "High.", "remediation": "Fix query."},
                        "f-fixed": {"impact": "Resolved.", "remediation": "None required."},
                    },
                })
            }

    async def noop_book(*_args, **_kwargs):
        return None

    monkeypatch.setattr(narrative_mod, "book_session_call", noop_book)
    await narrative_mod.write_narrative(FakeLlm(), sess, [conflicted, resolved], [], [])

    system_prompt = captured["messages"][0]["content"]
    assert "retest_status" in system_prompt
    assert "conflict requiring operator attention" in system_prompt
    assert "Never claim that all issues are resolved" in system_prompt
    assert "Never change or misstate the operator's reported status" in system_prompt
    assert "no reproducible retest result is resolved" in system_prompt

    data_msg = captured["messages"][2]["content"]
    payload = json.loads(data_msg.split("Engagement data:\n", 1)[1])
    assert payload["counts_by_status"] == {"fixed": 2}
    assert payload["resolution_summary"] == {
        "fixed": 1,
        "accepted_risk": 0,
        "unresolved": 1,
        "unresolved_critical": 1,
        "unresolved_high": 0,
        "fixed_with_reproducible_retest": 1,
        "fixed_with_reproducible_retest_ids": ["f-repro"],
    }
    by_id = {item["id"]: item for item in payload["findings"]}
    assert by_id["f-repro"]["status"] == "fixed"
    assert by_id["f-repro"]["retest_status"] == "reproducible"
    assert by_id["f-repro"]["retest_conflict"] is True
    assert by_id["f-fixed"]["status"] == "fixed"
    assert by_id["f-fixed"]["retest_status"] == "fixed"
    assert "retest_conflict" not in by_id["f-fixed"]
    assert conflicted.status == "fixed"
    assert resolved.status == "fixed"


@pytest.mark.asyncio
async def test_narrative_missing_entries_use_status_aware_remediation(monkeypatch):
    import json

    sess = _session()
    sess.id = "sess-1"
    sess.kind = "network"
    filler = [
        SimpleNamespace(
            id=f"f-pad-{i}", title=f"Filler {i}", severity="low", cvss=2.0,
            location=f"/pad/{i}", cwe=None, status="verified",
            retest_status=None, retest_at=None,
            description=None, remediation="Fix filler.",
            evidence_request=None, evidence_response=None,
        )
        for i in range(60)
    ]
    fixed_ok = SimpleNamespace(
        id="f-fixed-ok", title="Fixed Header", severity="low", cvss=3.1,
        location="/", cwe=None, status="fixed",
        retest_status="fixed", retest_at="2026-12-29T12:00:00Z",
        description="Header added.", remediation="Add HSTS header.",
        evidence_request=None, evidence_response=None,
    )
    fixed_conflict = SimpleNamespace(
        id="f-fixed-conflict", title="Fixed SQLi Conflict", severity="critical", cvss=9.8,
        location="/search", cwe="CWE-89", status="fixed",
        retest_status="reproducible", retest_at="2026-12-29T12:00:00Z",
        description="Still reproduces.", remediation="Parameterize query.",
        evidence_request=None, evidence_response=None,
    )
    unresolved = SimpleNamespace(
        id="f-open", title="Open CSRF", severity="medium", cvss=5.5,
        location="/account", cwe="CWE-352", status="verified",
        retest_status=None, retest_at=None,
        description="No token.", remediation="Add CSRF token.",
        evidence_request=None, evidence_response=None,
    )
    overflow_fixed = SimpleNamespace(
        id="f-overflow-fixed", title="Overflow Fixed Issue", severity="low", cvss=1.0,
        location="/legacy", cwe=None, status="fixed",
        retest_status="fixed", retest_at="2026-12-29T12:00:00Z",
        description="Patched.", remediation="Old remediation text.",
        evidence_request=None, evidence_response=None,
    )
    captured = {}

    class OmittingLlm:
        cfg = SimpleNamespace(provider="fake", model="fake-1")

        async def complete(self, messages):
            captured["messages"] = messages
            return {
                "content": json.dumps({
                    "executive_summary": "Summary.",
                    "overview": "Overview.",
                    "methodology": "Methodology.",
                    "posture": "Posture.",
                    "recommendations": ["Review findings."],
                    "findings": {},
                })
            }

    async def noop_book(*_args, **_kwargs):
        return None

    monkeypatch.setattr(narrative_mod, "book_session_call", noop_book)
    findings = [fixed_ok, fixed_conflict, unresolved, *filler, overflow_fixed]
    result = await narrative_mod.write_narrative(OmittingLlm(), sess, findings, [], [])

    payload = json.loads(captured["messages"][2]["content"].split("Engagement data:\n", 1)[1])
    prompt_ids = {item["id"] for item in payload["findings"]}
    assert len(prompt_ids) == 60
    assert "f-overflow-fixed" not in prompt_ids

    assert result["findings"]["f-fixed-ok"]["remediation"] == (
        "No further remediation required; finding is marked as fixed."
    )
    assert result["findings"]["f-fixed-conflict"]["remediation"] == (
        "Marked as fixed, but a later retest still reproduced this issue "
        "(conflict requiring operator attention). Parameterize query."
    )
    assert result["findings"]["f-open"]["remediation"] == "Add CSRF token."
    assert result["findings"]["f-overflow-fixed"]["remediation"] == (
        "No further remediation required; finding is marked as fixed."
    )

    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    pdf_bytes = build_pdf(_base_ctx([fixed_ok, fixed_conflict, unresolved, overflow_fixed], result, session=sess))
    assert pdf_bytes[:5] == b"%PDF-"
    assert "No further remediation required; finding is marked as fixed." in shown
    assert (
        "Marked as fixed, but a later retest still reproduced this issue "
        "(conflict requiring operator attention). Parameterize query."
    ) in shown
    assert "Add CSRF token." in shown
    assert "Old remediation text." not in shown


@pytest.mark.asyncio
async def test_narrative_fills_blank_remediation_and_enforces_retest_conflict(monkeypatch):
    import json

    sess = _session()
    sess.id = "sess-1"
    sess.kind = "network"
    fixed_missing = SimpleNamespace(
        id="f-fixed-missing", title="Fixed Missing Rem", severity="low", cvss=3.1,
        location="/a", cwe=None, status="fixed",
        retest_status="fixed", retest_at="2026-12-29T12:00:00Z",
        description=None, remediation="Old fix.",
        evidence_request=None, evidence_response=None,
    )
    fixed_empty = SimpleNamespace(
        id="f-fixed-empty", title="Fixed Empty Rem", severity="low", cvss=3.1,
        location="/b", cwe=None, status="fixed",
        retest_status=None, retest_at=None,
        description=None, remediation="Old fix.",
        evidence_request=None, evidence_response=None,
    )
    open_missing = SimpleNamespace(
        id="f-open-missing", title="Open Missing Rem", severity="medium", cvss=5.5,
        location="/c", cwe=None, status="verified",
        retest_status=None, retest_at=None,
        description=None, remediation="Apply patch.",
        evidence_request=None, evidence_response=None,
    )
    non_conflict_custom = SimpleNamespace(
        id="f-custom", title="Custom LLM Rem", severity="medium", cvss=5.0,
        location="/d", cwe=None, status="verified",
        retest_status=None, retest_at=None,
        description=None, remediation="Original remediation.",
        evidence_request=None, evidence_response=None,
    )
    conflicted = SimpleNamespace(
        id="f-conflict", title="Fixed Conflict", severity="critical", cvss=9.8,
        location="/e", cwe="CWE-89", status="fixed",
        retest_status="reproducible", retest_at="2026-12-29T12:00:00Z",
        description="Still vulnerable.", remediation="Parameterize the query.",
        evidence_request=None, evidence_response=None,
    )

    class PartialLlm:
        cfg = SimpleNamespace(provider="fake", model="fake-1")

        async def complete(self, _messages):
            return {
                "content": json.dumps({
                    "executive_summary": "Summary.",
                    "overview": "Overview.",
                    "methodology": "Methodology.",
                    "posture": "Posture.",
                    "recommendations": ["Review conflict."],
                    "findings": {
                        "f-fixed-missing": {"impact": "Low impact."},
                        "f-fixed-empty": {"impact": "Low impact.", "remediation": ""},
                        "f-open-missing": {"impact": "Medium impact.", "remediation": None},
                        "f-custom": {"impact": "Medium impact.", "remediation": "Rotate keys and add MFA."},
                        "f-conflict": {
                            "impact": "Critical database exposure.",
                            "remediation": "No further remediation required; issue is fixed.",
                        },
                    },
                })
            }

    async def noop_book(*_args, **_kwargs):
        return None

    monkeypatch.setattr(narrative_mod, "book_session_call", noop_book)
    result = await narrative_mod.write_narrative(
        PartialLlm(),
        sess,
        [fixed_missing, fixed_empty, open_missing, non_conflict_custom, conflicted],
        [],
        [],
    )

    assert result["findings"]["f-fixed-missing"]["remediation"] == (
        "No further remediation required; finding is marked as fixed."
    )
    assert result["findings"]["f-fixed-empty"]["remediation"] == (
        "No further remediation required; finding is marked as fixed."
    )
    assert result["findings"]["f-open-missing"]["remediation"] == "Apply patch."
    assert result["findings"]["f-custom"]["remediation"] == "Rotate keys and add MFA."
    assert result["findings"]["f-conflict"]["impact"] == "Critical database exposure."
    assert result["findings"]["f-conflict"]["remediation"] == (
        "Marked as fixed, but a later retest still reproduced this issue "
        "(conflict requiring operator attention). Parameterize the query."
    )
    assert "1 finding marked as fixed still reproduced on retest" in result["executive_summary"]


@pytest.mark.asyncio
async def test_narrative_executive_summary_discloses_retest_conflict(monkeypatch):
    import json

    sess = _session()
    sess.id = "sess-1"
    sess.kind = "network"
    conflict_one = SimpleNamespace(
        id="f-c1", title="SQLi Conflict", severity="critical", cvss=9.8,
        location="/search", cwe="CWE-89", status="fixed",
        retest_status="reproducible", retest_at="2026-12-29T12:00:00Z",
        description="Still vulnerable.", remediation="Parameterize.",
        evidence_request=None, evidence_response=None,
    )
    conflict_two = SimpleNamespace(
        id="f-c2", title="XSS Conflict", severity="high", cvss=7.5,
        location="/comment", cwe="CWE-79", status="fixed",
        retest_status="reproducible", retest_at="2026-12-29T12:00:00Z",
        description="Still reflects.", remediation="Encode output.",
        evidence_request=None, evidence_response=None,
    )
    fixed_clean = SimpleNamespace(
        id="f-ok", title="Fixed Header", severity="low", cvss=3.1,
        location="/", cwe=None, status="fixed",
        retest_status="fixed", retest_at="2026-12-29T12:00:00Z",
        description="Patched.", remediation="Keep HSTS enabled.",
        evidence_request=None, evidence_response=None,
    )

    def make_llm(summary: str, posture: str = "Posture.", recommendations: list[str] | None = None):
        class SummaryLlm:
            cfg = SimpleNamespace(provider="fake", model="fake-1")

            async def complete(self, _messages):
                return {
                    "content": json.dumps({
                        "executive_summary": summary,
                        "overview": "Overview.",
                        "methodology": "Methodology.",
                        "posture": posture,
                        "recommendations": [] if recommendations is None else recommendations,
                        "findings": {},
                    })
                }
        return SummaryLlm()

    async def noop_book(*_args, **_kwargs):
        return None

    monkeypatch.setattr(narrative_mod, "book_session_call", noop_book)

    one_note = "1 finding marked as fixed still reproduced on retest, a conflict requiring operator attention."
    two_note = "2 findings marked as fixed still reproduced on retest, a conflict requiring operator attention."
    one_posture = (
        "Security posture is not clear because 1 finding marked as fixed "
        "still reproduced on retest, requiring operator attention."
    )
    one_rec = (
        "Review and resolve the 1 finding marked as fixed that still "
        "reproduced on retest; operator attention is required."
    )

    # 1. Explicit denial text is stripped and replaced with deterministic disclosure.
    denial = "Retest found no reproducible issues requiring operator attention. All findings are fixed."
    from_denial = await narrative_mod.write_narrative(make_llm(denial), sess, [conflict_one], [], [])
    assert from_denial["executive_summary"] == one_note
    assert "no reproducible" not in from_denial["executive_summary"].lower()
    assert "all findings are fixed" not in from_denial["executive_summary"].lower()
    assert conflict_one.status == "fixed"

    # 2. Existing exact deterministic conflict note is preserved without duplication.
    disclosed = f"One issue remains unresolved. {one_note}"
    already_noted = await narrative_mod.write_narrative(make_llm(disclosed), sess, [conflict_one], [], [])
    assert already_noted["executive_summary"] == disclosed
    assert already_noted["executive_summary"].count(one_note) == 1

    # 3. Neutral useful prose is preserved and the deterministic note is appended.
    neutral = await narrative_mod.write_narrative(
        make_llm("Testing covered login and search APIs"),
        sess, [conflict_one], [], [],
    )
    assert neutral["executive_summary"] == f"Testing covered login and search APIs. {one_note}"

    # 4. Multiple conflicting findings use plural wording.
    plural = await narrative_mod.write_narrative(
        make_llm("Engagement complete"),
        sess, [conflict_one, conflict_two], [], [],
    )
    assert plural["executive_summary"] == f"Engagement complete. {two_note}"

    # 5. False all-clear summary, posture, and recommendations are stripped and replaced.
    all_clear = await narrative_mod.write_narrative(
        make_llm(
            "All findings are resolved and fixed. No further action is required.",
            posture="Security posture is all-clear with zero open vulnerabilities.",
            recommendations=[
                "No further remediation is required.",
                "All findings are fixed.",
            ],
        ),
        sess, [conflict_one], [], [],
    )
    assert all_clear["executive_summary"] == one_note
    assert all_clear["posture"] == one_posture
    assert all_clear["recommendations"] == [one_rec]
    assert conflict_one.status == "fixed"

    # 6. Mixed useful and contradictory content keeps useful parts and removes contradictions.
    mixed = await narrative_mod.write_narrative(
        make_llm(
            "Testing covered the public API. All findings are resolved.",
            posture="Authentication controls carry elevated risk. Overall posture is strong.",
            recommendations=[
                "No action is needed. Rotate database credentials.",
                "Monitor login anomaly alerts.",
            ],
        ),
        sess, [conflict_one], [], [],
    )
    assert mixed["executive_summary"] == f"Testing covered the public API. {one_note}"
    assert mixed["posture"] == f"Authentication controls carry elevated risk. {one_posture}"
    assert mixed["recommendations"] == [
        one_rec,
        "Rotate database credentials.",
        "Monitor login anomaly alerts.",
    ]

    # 7. PDF displays the corrected executive_summary, posture, and recommendations.
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    pdf_bytes = build_pdf(_base_ctx([conflict_one], all_clear, session=sess))
    assert pdf_bytes[:5] == b"%PDF-"
    assert one_note in shown
    assert one_posture in shown
    assert f"1. {one_rec}" in shown
    assert all("all-clear" not in t.lower() for t in shown)
    assert all("no further remediation is required" not in t.lower() for t in shown)

    # 8. No-conflict behavior remains completely unchanged.
    no_conflict = await narrative_mod.write_narrative(
        make_llm(
            "All findings are fixed.",
            posture="Overall security posture is clean.",
            recommendations=["No further remediation is required."],
        ),
        sess, [fixed_clean], [], [],
    )
    assert no_conflict["executive_summary"] == "All findings are fixed."
    assert no_conflict["posture"] == "Overall security posture is clean."
    assert no_conflict["recommendations"] == ["No further remediation is required."]


@pytest.mark.asyncio
async def test_narrative_falls_back_on_non_dict_json_responses(monkeypatch):
    import json

    sess = _session()
    sess.id = "sess-1"
    sess.kind = "network"
    finding = _finding(
        id="f-1", title="Open XSS", severity="medium", status="verified",
        remediation="Encode output.", evidence_request=None, evidence_response=None,
    )

    def make_llm(content: str):
        class StaticLlm:
            cfg = SimpleNamespace(provider="fake", model="fake-1")

            async def complete(self, _messages):
                return {"content": content}
        return StaticLlm()

    async def noop_book(*_args, **_kwargs):
        return None

    monkeypatch.setattr(narrative_mod, "book_session_call", noop_book)
    expected_fallback = narrative_mod._fallback(sess, [finding], reason=narrative_mod.BAD_OUTPUT)

    for raw in ("[]", "null", json.dumps("plain text")):
        result = await narrative_mod.write_narrative(make_llm(raw), sess, [finding], [], [])
        assert result == expected_fallback

    valid = json.dumps({
        "executive_summary": "Valid summary.",
        "overview": "Valid overview.",
        "methodology": "Valid methodology.",
        "posture": "Valid posture.",
        "recommendations": ["Encode output."],
        "findings": {
            "f-1": {"impact": "Session hijack.", "remediation": "Escape HTML."},
        },
    })
    ok = await narrative_mod.write_narrative(make_llm(valid), sess, [finding], [], [])
    assert ok["executive_summary"] == "Valid summary."
    assert ok["findings"]["f-1"] == {"impact": "Session hijack.", "remediation": "Escape HTML."}


def _model_answering(remediation):
    class Llm:
        cfg = SimpleNamespace(provider="fake", model="fake-1")

        async def complete(self, _messages):
            return {"content": json.dumps({
                "executive_summary": "Summary.",
                "findings": {fid: {"impact": "Model impact.", "remediation": remediation}
                             for fid in ("f-1", "f-2")},
            })}
    return Llm()


def _rendered(monkeypatch):
    shown = []

    class Recorded(pdf_mod.Paragraph):
        def __init__(self, text, *args, **kwargs):
            if text:
                shown.append(text)
            super().__init__(text, *args, **kwargs)

    monkeypatch.setattr(pdf_mod, "Paragraph", Recorded)
    return shown


async def _no_booking(*_args, **_kwargs):
    return None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["verified", "fixed"])
async def test_report_prints_operator_edits_as_written(monkeypatch, status):
    monkeypatch.setattr(narrative_mod, "book_session_call", _no_booking)
    sess = _session()
    sess.id, sess.kind = "sess-1", "network"
    common = dict(status=status, retest_status="reproducible", evidence_request=None, evidence_response=None)
    edited = _finding(id="f-1", title="Login \u2013 SQL injection", severity="low", cvss=3.1,
                      description="Seen on \u201cstaging\u201d only.",
                      remediation="Upgrade to 4.2 \u2014 then rotate keys.",
                      **common)
    untouched = _finding(id="f-2", title="Search \u2013 XSS", description="Reflected \u201cq\u201d.",
                         remediation="Encode output.", **common)
    operator_fields = {"f-1": {"title", "description", "severity", "remediation"}, "f-2": {"status"}}

    narrative = await narrative_mod.write_narrative(
        _model_answering("Model advice."), sess, [edited, untouched], [], [], operator_fields=operator_fields)
    assert narrative["findings"]["f-1"] == {"impact": "Model impact.", "remediation": edited.remediation}
    assert narrative["findings"]["f-2"]["remediation"] != untouched.remediation

    shown = _rendered(monkeypatch)
    stale = {**narrative, "findings": {"f-1": {"impact": "Model impact.", "remediation": "Model advice."}}}
    build_pdf(_base_ctx([edited], stale, session=sess, operator_fields=operator_fields))
    assert shown.count(edited.title) == 2
    assert edited.description in shown
    assert edited.remediation in shown
    assert "Model advice." not in shown

    shown.clear()
    build_pdf(_base_ctx([untouched], narrative, session=sess, operator_fields=operator_fields))
    assert shown.count("Search - XSS") == 2
    assert 'Reflected "q".' in shown
    assert narrative["findings"]["f-2"]["remediation"] in shown


@pytest.mark.asyncio
async def test_report_keeps_remediation_the_operator_cleared_empty(monkeypatch):
    monkeypatch.setattr(narrative_mod, "book_session_call", _no_booking)
    sess = _session()
    sess.id, sess.kind = "sess-1", "network"
    finding = _finding(id="f-1", remediation=None, evidence_request=None, evidence_response=None)
    operator_fields = {"f-1": {"remediation"}}

    for llm in (_model_answering("Model advice."), None):
        narrative = await narrative_mod.write_narrative(
            llm, sess, [finding], [], [], operator_fields=operator_fields)
        assert narrative["findings"]["f-1"]["remediation"] == ""
        shown = _rendered(monkeypatch)
        build_pdf(_base_ctx([finding], narrative, session=sess, operator_fields=operator_fields))
        assert shown[shown.index("Remediation") + 1] == "-"
        monkeypatch.undo()
        monkeypatch.setattr(narrative_mod, "book_session_call", _no_booking)


def test_pdf_contents_accept_markup_in_a_finding_title(monkeypatch):
    shown = _rendered(monkeypatch)
    finding = _finding(title="XSS via <script> & <b>", evidence_request=None, evidence_response=None,
                       remediation=None)
    data = build_pdf(_base_ctx([finding], _narrative(), operator_fields={"finding-1": {"title"}}))
    assert data[:5] == b"%PDF-"
    assert shown.count("XSS via &lt;script&gt; &amp; &lt;b&gt;") == 2


def test_code_review_labels_verified_findings_as_confirmed_in_code(monkeypatch):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    finding = _finding(evidence_request="app.py:12", evidence_response="raw SQL", remediation="Parameterize.")
    build_pdf(_base_ctx([finding], _narrative(), kind="code"))
    assert shown.count("Confirmed in Code") == 2
    assert "Verified" not in shown

    shown.clear()
    build_pdf(_base_ctx([finding], _narrative(), kind="network"))
    assert shown.count("Verified") == 2
    assert "Confirmed in Code" not in shown


def test_narrative_prompt_does_not_ask_for_posture_twice():
    from redcell_core.engine.reporting.narrative import _SYSTEM

    assert "headline risk, and the overall security posture" not in _SYSTEM
    assert "without repeating the executive summary" in _SYSTEM


@pytest.mark.parametrize("kind", ["code", "osint"])
def test_fallback_overview_does_not_describe_a_network_test(kind):
    sess = _session()
    sess.kind = kind
    finding = _finding(remediation=None, evidence_request=None, evidence_response=None)
    overview = narrative_mod._fallback(sess, [finding], reason=narrative_mod.NO_MODEL)["overview"]
    assert "attack surface" not in overview
    assert "exploitable conditions" not in overview


def test_code_review_renders_prose_evidence_as_body_and_numbered_lines_in_box():
    prose = _finding(
        evidence_request=None,
        evidence_response="The login handler builds a SQL query by concatenating user input without escaping.",
        remediation="Parameterize the query.",
    )
    numbered = _finding(
        evidence_request=None,
        evidence_response="214: cursor.execute(f\"SELECT * FROM users WHERE id={uid}\")",
        remediation="Parameterize the query.",
    )
    st = pdf_mod._styles()
    prose_block = pdf_mod._finding_detail(st, prose, {}, kind="code")
    ev_idx = next(i for i, b in enumerate(prose_block) if getattr(b, "getPlainText", lambda: "")() == "Evidence")
    assert prose_block[ev_idx + 1].style.name == "rc_body"

    numbered_block = pdf_mod._finding_detail(st, numbered, {}, kind="code")
    ev_idx = next(i for i, b in enumerate(numbered_block) if getattr(b, "getPlainText", lambda: "")() == "Evidence")
    assert numbered_block[ev_idx + 1].style.name == "rc_evidence"

    network_block = pdf_mod._finding_detail(st, prose, {}, kind="network")
    ev_idx = next(i for i, b in enumerate(network_block) if getattr(b, "getPlainText", lambda: "")() == "Evidence")
    assert network_block[ev_idx + 1].style.name == "rc_evidence"


def test_code_review_prose_with_https_url_is_not_treated_as_code():
    assert not pdf_mod._looks_like_code(
        "The endpoint redirects to https://example.com without checking the target host."
    )
    assert not pdf_mod._looks_like_code("The handler accepts user input; validation is missing.")
    assert not pdf_mod._looks_like_code("The redirect goes to https://example.com/?next=/admin after login.")
    assert pdf_mod._looks_like_code("run(user_input);")
    assert pdf_mod._looks_like_code("DEBUG=True\nALLOW_GUESTS=True")
    assert pdf_mod._looks_like_code("  42 | const q = 'SELECT * FROM users WHERE id=' + id;")
    assert pdf_mod._looks_like_code("src/auth.py:12: password = 'secret'")


def test_reviewed_files_extracts_source_files_from_tool_events():
    events = [
        SimpleNamespace(type="thought", text="$ cat /src/ignored.py"),
        SimpleNamespace(type="tool", text="note without command prefix /src/ignored2.py"),
        SimpleNamespace(type="tool", text="$ nl -ba /src/app/auth.py | sed -n '1,40p'"),
        SimpleNamespace(type="tool", text="$ sed -n '10,30p' /src/api/users.py"),
        SimpleNamespace(type="tool", text="$ sed -n -e '1,5p' /src/api/roles.py"),
        SimpleNamespace(type="tool", text="$ rg -n 'a|b' /src/db/queries.py /src/db /src"),
        SimpleNamespace(type="tool", text="$ grep -rn -e secret /src/config/settings.py /src/config/ 2>/dev/null"),
        SimpleNamespace(type="tool", text="$ cd /src/web && head -n 50 views.py && cat ../Dockerfile"),
        SimpleNamespace(type="tool", text="$ cat /src/.git/HEAD /etc/passwd /src/app/*.py"),
        SimpleNamespace(type="tool", text="$ find /src -name '*.py'"),
        SimpleNamespace(type="tool", text='$ cat "/src/My App/main.py" /src/app/auth.py'),
    ]
    assert reviewed_files(events) == [
        "Dockerfile",
        "My App/main.py",
        "api/roles.py",
        "api/users.py",
        "app/auth.py",
        "config/settings.py",
        "db/queries.py",
        "web/views.py",
    ]


def test_pdf_and_json_include_files_reviewed(monkeypatch):
    files = [f"src/mod{i:03d}.py" for i in range(pdf_mod.MAX_REVIEWED_FILES + 2)]
    shown = _rendered(monkeypatch)
    data = build_pdf(_base_ctx([], _narrative(with_findings=False), kind="code", files_reviewed=files))
    assert data[:5] == b"%PDF-"
    assert "Files Reviewed" in shown
    assert f"{len(files)} source files named in the read commands recorded during this review." in shown
    assert any("src/mod000.py" in t and "and 2 more" in t for t in shown)
    assert all("src/mod200.py" not in t for t in shown)

    export = build_json_export(
        report_ref="R", title="T", kind="code", generated_at="t", session=_session(),
        findings=[], hosts=[], loot=[], intel_entities=[], narrative={}, files_reviewed=files,
    )
    assert export["filesReviewed"] == files

    shown.clear()
    build_pdf(_base_ctx([], _narrative(with_findings=False), kind="code"))
    assert "Files Reviewed" not in shown


@pytest.mark.parametrize(("command", "files"), [
    ("head -n 5 /src/a.py>/tmp/out.txt", ["a.py"]),
    ("cat /src/a.py 2>&1 >/src/out.txt", ["a.py"]),
    ("cd /src/app\ncat auth.py", ["app/auth.py"]),
    ("cat \\\n  /src/a.py", ["a.py"]),
    ("cat /src/a.py # inspect handler's input", ["a.py"]),
    ("cat '/src/a#1.py'", ["a#1.py"]),
    ("grep -n ';' /src/a.py", ["a.py"]),
    ("(cd /src && cat a.py)", ["a.py"]),
    ("cd /tmp && cat config.py", []),
    ("cd /src && cd && cat config.py", []),
    ("cat notes.txt", []),
    ("cat -e /src/a.py", ["a.py"]),
    ("tail -f /src/a.py", ["a.py"]),
    ("sed -e p -f /src/x.sed /src/a.py", ["a.py"]),
    ("cat <<'EOF' > /tmp/x\ncat /src/a.py\nit's\nEOF", []),
    ("cat <<'EOF'\nit's ignored\ncat /src/b.py\nEOF\ncat /src/a.py", ["a.py"]),
    ("cat <<EOF > /tmp/x; cat /src/a.py\nEOF", ["a.py"]),
    ("cd /src && rg --max-depth 2 req.body a.py", ["a.py"]),
    ("cd /src && grep --context 3 req.body a.py", ["a.py"]),
    ("sed --expression 's/x/b.py/' /src/a.py", ["a.py"]),
    ("cat '/src/a.py", []),
    ("cat < /src/a.py", ["a.py"]),
    ("grep -n secret 0</src/a.py >/src/out.txt", ["a.py"]),
    ("cat /src/a.py < /src/b.py", ["a.py"]),
    ("cat - /src/a.py < /src/b.py", ["a.py", "b.py"]),
    ("cat 3< /src/a.py", []),
    ("cat < /src/a.py <<< text", []),
    ("cat /src/app/[ab].py", []),
    ("cat < /src/app/[ab].py", []),
    ("cat '/src/app/[id]/page.tsx' /src/app/\\[slug\\]/page.tsx", ["app/[id]/page.tsx", "app/[slug]/page.tsx"]),
    ("grep -n [ab] /src/a.py", ["a.py"]),
    ("cd /src/[ab] && cat a.py /src/b.py", ["b.py"]),
])
def test_reviewed_files_reads_the_command_like_a_shell(command, files):
    assert reviewed_files([SimpleNamespace(type="tool", text=f"$ {command}")]) == files


def test_code_review_prose_evidence_keeps_its_spacing():
    finding = _finding(evidence_request=None, evidence_response="open('my  file.txt')",
                       remediation="Validate the name.")
    block = pdf_mod._finding_detail(pdf_mod._styles(), finding, {}, kind="code")
    assert any("my\xa0\xa0file.txt" in getattr(b, "getPlainText", lambda: "")() for b in block)


def test_executors_can_pass_evidence_with_a_reported_finding():
    from redcell_core.engine.tools import EXECUTOR_TOOLS

    report = next(t["function"] for t in EXECUTOR_TOOLS if t["function"]["name"] == "report")
    assert "evidence" in report["parameters"]["properties"]["finding"]["properties"]


def test_every_session_kind_has_its_own_fallback_overview():
    overviews = narrative_mod._FALLBACK_OVERVIEW
    assert overviews.keys() == narrative_mod._FALLBACK_METHOD.keys()
    assert len(set(overviews.values())) == len(overviews)


def test_pdf_prints_locations_references_and_collected_values_as_stored(monkeypatch):
    shown = _rendered(monkeypatch)
    url = "https://t.lab/a?ids=1,,2"
    finding = _finding(location=url, references=[f"{url}#ref", "Guide \u2013 4.7"], cvss_vector="CVSS:3.1/AV:N,,x",
                       evidence_request=None, evidence_response=None, remediation=None)
    traffic = SimpleNamespace(method="GET", url=f"{url}#sent", request_headers="", request_body="",
                              response_headers="", response_body="")
    data = build_pdf(_base_ctx(
        [finding], _narrative(), evidence_map={finding.id: [traffic]},
        hosts=[SimpleNamespace(host="a,,b.lab", ip="fe80::1,,2", ports=[], tech=[], source="nmap")],
        loot=[SimpleNamespace(kind="credential", label="admin", value="Pa  ss ,rd", source="login")],
        left_on_target=[SimpleNamespace(kind="file", location="/tmp/a ,b", host=None, description="", note="", status="left")],
    ))

    assert data[:5] == b"%PDF-"
    for value in (url, f"{url}#ref", "Guide \u2013 4.7", "CVSS:3.1/AV:N,,x", f"Captured Traffic: GET {url}#sent",
                  "a,,b.lab", "fe80::1,,2", "Pa&nbsp;&nbsp;ss ,rd", "/tmp/a ,b"):
        assert value in shown, value


def test_pdf_fonts_have_glyphs_for_cyrillic_extended_latin_and_greek():
    from reportlab.pdfbase import pdfmetrics

    samples = {
        "cyrillic": "Проверка доступа",
        "extended_latin": "Əlçatan şəbəkə",
        "greek": "Έλεγχος πρόσβασης",
    }
    finding = _finding(
        title=samples["cyrillic"],
        description=samples["extended_latin"],
        evidence_request=samples["greek"],
        evidence_response=samples["cyrillic"],
        remediation=samples["extended_latin"],
    )
    session = _session()
    session.name = samples["cyrillic"]
    ctx = _base_ctx(
        [finding],
        _narrative(),
        session=session,
        operator_fields={"finding-1": {"title"}},
    )
    data = build_pdf(ctx)
    assert data[:5] == b"%PDF-"

    styles = pdf_mod._styles()
    for style_key in ("title", "body", "covervalue", "mono", "evidence"):
        font = pdfmetrics.getFont(styles[style_key].fontName)
        char_widths = getattr(getattr(font, "face", None), "charWidths", None)
        assert isinstance(char_widths, dict), f"{style_key} font {font.fontName} is not a TrueType font"
        for label, text in samples.items():
            missing = [ch for ch in text if not ch.isspace() and ord(ch) not in char_widths]
            assert not missing, f"{style_key} font {font.fontName} missing {label} glyphs: {missing}"


@pytest.mark.parametrize(("size", "width", "height"), [
    ((1000, 100), pdf_mod.COVER_TEXT_WIDTH, pdf_mod.COVER_TEXT_WIDTH / 10),
    ((300, 300), 22 * mm, 22 * mm),
    ((40, 20), 44 * mm, 22 * mm),
])
def test_a_logo_fits_the_cover_and_keeps_its_proportions(size, width, height):
    png = BytesIO()
    Image.new("RGB", size, "navy").save(png, "PNG")
    url = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
    logo = pdf_mod._cover(pdf_mod._styles(), {
        "logo_data_url": url, "title": "T", "report_id": "R", "classification": "C",
        "generated_at": "2026-12-01T09:00:00Z", "session": SimpleNamespace(client="", name="S", targets=[]),
    })[1]
    assert (logo.drawWidth, logo.drawHeight) == pytest.approx((width, height))
    assert logo.drawWidth <= 170 * mm
