"""A report names open shells and listeners, says how to fix each finding and dates itself in a named zone."""

import json
from types import SimpleNamespace

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.reporting import generate as generate_mod
from redcell_core.engine.reporting import pdf as pdf_mod
from redcell_core.engine.reporting.footholds import left_summary, listener_row, shell_row, where_left
from redcell_core.engine.reporting.narrative import _count_sentence, write_narrative
from redcell_core.engine.reporting.remediation import FIXES, NO_FIX, remediation_for
from redcell_core.engine.runner import LiveRunner
from redcell_core.finding_match import FAMILIES
from redcell_core.models import File, Listener, Report, Shell
from redcell_core.repositories import listeners as listeners_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import shells as shells_repo
from redcell_core.repositories import target_artifacts as artifacts_repo
from redcell_core.schemas import LlmSettings
from sqlalchemy import delete
from test_objective_mode import _cleanup, _session_run
from test_reporting import _base_ctx, _narrative


def _finding(fid="f1", severity="high", title="Odd thing", cwe=None, remediation=None):
    return SimpleNamespace(id=fid, title=title, severity=severity, cvss=None, cwe=cwe, location="/", status="candidate",
                           remediation=remediation, evidence_request=None, evidence_response=None)


def _shell(**kw):
    return SimpleNamespace(**{"id": "sh-1", "remote_addr": "10.0.0.5:51000", "created_at": "t", **kw})


LISTENER = SimpleNamespace(id="ls-1", bind="0.0.0.0:4444", created_at="t")


@pytest.fixture
async def report(monkeypatch):
    stored = []

    async def put(bucket, key, data, content_type):
        stored.append(json.loads(data))

    monkeypatch.setattr(generate_mod.storage, "put", put)
    sid, rid = await _session_run("Assess the shop.")
    async with session_scope() as s:
        row = await reports_repo.create(s, sid, "T", ["json"])

    async def generate():
        await generate_mod.generate_report(row.id)
        return stored[-1]["leftOnTarget"]

    yield SimpleNamespace(sid=sid, rid=rid, generate=generate)
    async with session_scope() as s:
        for model in (File, Shell, Listener):
            await s.execute(delete(model).where(model.session_id == sid))
        await s.execute(delete(Report).where(Report.id == row.id))
    await _cleanup(sid)


async def test_open_shells_and_listeners_are_left_on_the_target(report):
    async with session_scope() as s:
        for remote, status in (("10.0.0.5:51000", "running"), ("10.0.0.5:52000", "closed"), (None, "running")):
            await shells_repo.create(s, {"session_id": report.sid, "kind": "reverse", "label": "revsh",
                                         "status": status, "remote_addr": remote})
        await shells_repo.create(s, {"session_id": report.sid, "kind": "tool", "label": "web", "status": "running"})
        for port, status in ((4444, "listening"), (4445, "closed"), (4446, "error")):
            await listeners_repo.create(s, {"session_id": report.sid, "kind": "tcp", "bind": f"0.0.0.0:{port}",
                                            "status": status, "sessions_count": 1})
        await artifacts_repo.create(s, {"session_id": report.sid, "run_id": report.rid, "kind": "file",
                                        "host": "10.0.0.5", "location": "/tmp/x.sh", "source": "agent",
                                        "status": "left"})
    left = await report.generate()
    assert [(x["kind"], x["location"], x["status"]) for x in left] == [
        ("reverse shell", "10.0.0.5:51000", "open"), ("listener", "0.0.0.0:4444", "open"),
        ("file", "/tmp/x.sh", "left")]
    assert left[0]["host"] == "10.0.0.5"


async def test_closed_connections_leave_nothing(report):
    async with session_scope() as s:
        await shells_repo.create(s, {"session_id": report.sid, "kind": "reverse", "label": "revsh",
                                     "status": "closed", "remote_addr": "10.0.0.5:51000"})
    assert await report.generate() == []


def _printed(monkeypatch, ctx):
    shown = []
    paragraph = pdf_mod._p
    monkeypatch.setattr(pdf_mod, "_p", lambda text, style: shown.append(text) or paragraph(text, style))
    verbatim = pdf_mod._verbatim
    monkeypatch.setattr(pdf_mod, "_verbatim", lambda text, style: shown.append(text) or verbatim(text, style))
    pdf_mod.build_pdf(ctx)
    return shown


def test_the_pdf_says_so_up_front_and_in_its_own_section(monkeypatch):
    left = [shell_row(_shell()), listener_row(LISTENER)]
    shown = _printed(monkeypatch, _base_ctx([], _narrative(with_findings=False), left_on_target=left))
    assert "Left on Target" in shown and "10.0.0.5:51000" in shown and "0.0.0.0:4444" in shown
    note = shown.index(left_summary(left))
    assert "1 reverse shell still open, 1 listener still open" in shown[note]
    assert shown.index("Executive Summary") < note < shown.index("Engagement Overview")


def test_a_clean_target_gets_no_note(monkeypatch):
    shown = _printed(monkeypatch, _base_ctx([], _narrative(with_findings=False)))
    assert left_summary([]) == "" and not any("something to close" in (t or "") for t in shown)


def test_the_summary_counts_changes_too():
    change = SimpleNamespace(kind="file", status="left")
    text = left_summary([shell_row(_shell()), shell_row(_shell(id="sh-2")), change])
    assert "2 reverse shells still open, 1 change not removed from the targets" in text


def test_the_cover_date_names_its_zone(monkeypatch):
    ctx = _base_ctx([], _narrative(with_findings=False), generated_at="2026-12-21T22:14:03.123456+00:00")
    assert any("2026-12-21 22:14 UTC" in (t or "") for t in _printed(monkeypatch, ctx))


@pytest.mark.parametrize("severities,text", [
    ([], "The engagement recorded no findings."),
    (["critical", "high"], "The engagement identified 2 findings, including 1 unresolved critical severity issue "
                           "and 1 unresolved high severity issue."),
    (["high"], "The engagement identified 1 finding, including 1 unresolved high severity issue."),
    (["critical", "critical", "low"], "The engagement identified 3 findings, including 2 unresolved critical "
                                      "severity issues."),
    (["low"], "The engagement identified 1 finding, none of them critical or high severity."),
])
def test_counts_read_well(severities, text):
    assert _count_sentence([_finding(severity=s) for s in severities]) == text


def test_every_known_weakness_has_a_fix():
    assert set(FIXES) == {f.name for f in FAMILIES}


def test_a_missing_remediation_is_filled_by_weakness():
    assert remediation_for(_finding(remediation="Patch it.")) == "Patch it."
    assert remediation_for(_finding(cwe="CWE-89")) == FIXES["sqli"]
    assert remediation_for(_finding(title="Reflected XSS in search")) == FIXES["xss"]
    assert remediation_for(_finding(title="SQL injection and XSS")) == NO_FIX
    assert remediation_for(_finding()) == NO_FIX


async def test_the_model_sees_what_is_left_and_gaps_are_filled():
    session = SimpleNamespace(id="ses-none", name="S", client="C", scope=[], targets=[], roe="", kind="network")

    class Llm:
        cfg = LlmSettings(provider="moonshot", model="kimi-k3")

        async def complete(self, messages):
            self.messages = messages
            return {"content": json.dumps({"executive_summary": "x", "findings": {
                "f1": {"impact": "Bad.", "remediation": ""}, "f2": {"impact": "Bad.", "remediation": "Do this."}}})}

    llm = Llm()
    findings = [_finding(cwe="CWE-89"), _finding("f2"), _finding("f3", cwe="CWE-79")]
    out = await write_narrative(llm, session, findings, [], [], left_on_target=[shell_row(_shell())])
    assert "10.0.0.5:51000" in llm.messages[-1]["content"]
    assert {k: v["remediation"] for k, v in out["findings"].items()} == {
        "f1": FIXES["sqli"], "f2": "Do this.", "f3": FIXES["xss"]}


class _Eof:
    async def read(self, n):
        return b""


class _EndedStream:
    stdout = stderr = _Eof()

    async def wait(self):
        return 0

    def close(self):
        return None


@pytest.mark.parametrize("starts", [True, False])
async def test_a_remote_listener_that_ended_is_not_reported_as_open(report, starts):
    class Backend:
        async def open_stream(self, args):
            if not starts:
                raise RuntimeError("no container")
            return _EndedStream()

    async with session_scope() as s:
        listener = await listeners_repo.create(s, {"session_id": report.sid, "kind": "tcp", "bind": "0.0.0.0:4444",
                                                   "status": "listening", "sessions_count": 0})
        shell = await shells_repo.create(s, {"session_id": report.sid, "kind": "reverse", "label": "revsh",
                                             "status": "running"})
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    runner = LiveRunner(bus, report.rid)
    runner.session_id, runner.backend = report.sid, Backend()
    await runner._remote_listener_bridge(4444, listener.id, shell.id)
    assert await report.generate() == []


@pytest.mark.parametrize("host,location,named", [
    ("web", "/var/www/web/shell.php", True),
    ("10.0.0.5", "10.0.0.50:4444", True),
    ("web", "web-02:/tmp/x", True),
    ("10.0.0.5", "10.0.0.5:4444", False),
    ("web", "https://web/shell.php", False),
    ("web", "https://" + "web" + "@other.lab/shell.php", True),
    ("2001:db8::1", "https://[2001:db8::1:2]/shell.php", True),
    ("2001:db8::1", "https://[2001:DB8::1]:8443/shell.php", False),
    ("login", "https://log\u0131n/shell.php", True),
    ("web", "web\u00e9:/tmp/x", True),
])
def test_where_left_names_the_host_unless_the_location_starts_with_it(host, location, named):
    expected = f"{location} ({host})" if named else location
    assert where_left(SimpleNamespace(host=host, location=location)) == expected
