"""Report evidence (issue #199): stable SARIF rule ids and regions, CVSS vector
and references, JSON export schema and counts, PDF screenshots. Pure, no DB."""

import html
import json
import time
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image as PILImage
from redcell_core.engine import webscan
from redcell_core.engine.reporting import pdf as pdf_mod
from redcell_core.engine.reporting.generate import build_json_export, select_evidence_images
from redcell_core.engine.reporting.pdf import build_pdf
from redcell_core.engine.reporting.sarif import build_sarif, code_places
from redcell_core.repositories.findings import normalize_references

VECTOR = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"


def _finding(**kw):
    base = dict(id="finding-1", title="SQL Injection", severity="critical", cvss=9.8,
                location="https://acme.test/api/search", cwe="CWE-89", status="verified",
                evidence_request=None, evidence_response=None, remediation=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _run(findings):
    return build_sarif(findings)["runs"][0]


# ---- SARIF rule ids ----

def test_rule_id_is_the_normalized_cwe_and_shared():
    run = _run([_finding(id="a", cwe="CWE-89", title="SQLi in search"),
                _finding(id="b", cwe="89", title="SQLi in login")])
    assert [r["ruleId"] for r in run["results"]] == ["CWE-89", "CWE-89"]
    assert [r["id"] for r in run["tool"]["driver"]["rules"]] == ["CWE-89"]


def test_title_rule_id_is_deterministic_across_runs():
    first = _run([_finding(cwe=None, title="Open Redirect")])["results"][0]["ruleId"]
    second = _run([_finding(cwe=None, title="  open   REDIRECT ")])["results"][0]["ruleId"]
    assert first == second
    assert first.startswith("RC-") and len(first) == 13


def test_distinct_titles_give_distinct_rule_ids():
    run = _run([_finding(id="a", cwe=None, title="Open Redirect"),
                _finding(id="b", cwe=None, title="Missing HSTS")])
    ids = [r["ruleId"] for r in run["results"]]
    assert ids[0] != ids[1]
    assert len(run["tool"]["driver"]["rules"]) == 2


def test_unparseable_cwe_falls_back_to_title_id():
    rid = _run([_finding(cwe="sql injection")])["results"][0]["ruleId"]
    assert rid.startswith("RC-")


# ---- SARIF regions ----

def _loc(location):
    return _run([_finding(location=location)])["results"][0]["locations"][0]["physicalLocation"]


def test_path_line_location_gets_a_region():
    loc = _loc("src/app.py:42")
    assert loc["artifactLocation"]["uri"] == "src/app.py"
    assert loc["region"] == {"startLine": 42}


def test_path_line_col_location_gets_a_column():
    loc = _loc("src/app.py:42:7")
    assert loc["artifactLocation"]["uri"] == "src/app.py"
    assert loc["region"] == {"startLine": 42, "startColumn": 7}


def test_bare_source_file_with_line_gets_a_region():
    assert _loc("app.py:3")["region"] == {"startLine": 3}


def _places(location):
    out = []
    for loc in _run([_finding(location=location)])["results"][0]["locations"]:
        phys = loc.get("physicalLocation")
        if phys:
            region = phys.get("region", {})
            out.append((phys["artifactLocation"]["uri"], region.get("startLine"), region.get("endLine")))
    return out


@pytest.mark.parametrize("location, expected", [
    ("/src/vulnerabilities/api/src/LoginController.php:60,86,96", [
        ("vulnerabilities/api/src/LoginController.php", 60, None),
        ("vulnerabilities/api/src/LoginController.php", 86, None),
        ("vulnerabilities/api/src/LoginController.php", 96, None)]),
    ("/src/vulnerabilities/api/src/User.php:40-46 and /src/vulnerabilities/api/public/index.php:43-48", [
        ("vulnerabilities/api/src/User.php", 40, 46), ("vulnerabilities/api/public/index.php", 43, 48)]),
    ("/src/api/UserController.php:85 (getUser), 115 (getAllUsers), 154 (addUser), ...", [
        ("api/UserController.php", 85, None), ("api/UserController.php", 115, None),
        ("api/UserController.php", 154, None)]),
    ("src/app.py:10-20, 30-35", [("src/app.py", 10, 20), ("src/app.py", 30, 35)]),
    ("src/app.py:40 and 60", [("src/app.py", 40, None), ("src/app.py", 60, None)]),
    ("src/app.py:12, 3 occurrences", [("src/app.py", 12, None)]),
    ("src/app.py:12, 10.0.0.5", [("src/app.py", 12, None)]),
    ("src/app.py:46-40", [("src/app.py", 46, None)]),
    ("src/app.py\nsrc/lib.py:12", [("src/app.py", None, None), ("src/lib.py", 12, None)]),
    ("src/My App/main.cs\r\nsrc/lib.py:12", [("src/My%20App/main.cs", None, None), ("src/lib.py", 12, None)]),
])
def test_each_place_in_a_location_gets_its_own_entry(location, expected):
    assert _places(location) == expected


@pytest.mark.parametrize("location, expected", [
    ("src/app.py (line 42)", ("src/app.py", 42, None)),
    ("src/app.py (lines 42-50)", ("src/app.py", 42, 50)),
    ("src/app.py, line 42", ("src/app.py", 42, None)),
    ("src/app.py line 42", ("src/app.py", 42, None)),
    ("src/app.py#L42-L50", ("src/app.py", 42, 50)),
    ("login() in `src/auth/login.py:42`, reached from the router", ("src/auth/login.py", 42, None)),
    ("The query in src/db.py:7 (called by https://acme.test/x.php:3)", ("src/db.py", 7, None)),
    ("src/db.py:7,https://acme.test/a,b/x.php:3", ("src/db.py", 7, None)),
    ("Express.js handler (src/server.ts:12)", ("src/server.ts", 12, None)),
    ("src\\api\\users.py:214", ("src/api/users.py", 214, None)),
    ("C:\\code\\app\\main.py:42", ("file:///C:/code/app/main.py", 42, None)),
    ("/var/www/html/config.php:12", ("file:///var/www/html/config.php", 12, None)),
    ("./src/app.py:3", ("src/app.py", 3, None)),
    ("/src/Dockerfile:3", ("Dockerfile", 3, None)),
    ("/src/bin/run:3", ("bin/run", 3, None)),
    ("app/(auth)/users/[id]/page.tsx:9", ("app/%28auth%29/users/%5Bid%5D/page.tsx", 9, None)),
    ("src/My App/main.cs:12", ("src/My%20App/main.cs", 12, None)),
    ("src/My App/main.cs#L12", ("src/My%20App/main.cs", 12, None)),
    ("C:\\My App\\main.cs:5", ("file:///C:/My%20App/main.cs", 5, None)),
    ("src\\My App\\main.cs:5", ("src/My%20App/main.cs", 5, None)),
    ("/src/config/db.php", ("config/db.php", None, None)),
    ("package.json (lodash 4.17.1)", ("package.json", None, None)),
])
def test_location_text_becomes_a_clean_path_and_region(location, expected):
    assert _places(location) == [expected]


@pytest.mark.parametrize("gap", [" " * 16000, " line" + " " * 16000])
def test_a_long_run_of_spaces_after_a_path_is_parsed_quickly(gap):
    started = time.perf_counter()
    places = code_places(f"src/app.py{gap}x")
    assert time.perf_counter() - started < 2
    assert places == [("src/app.py", {})]


@pytest.mark.parametrize("text", [
    "src/My App/a.cs#L" + " " * 16000 + "x",
    "src\\My App\\a.cs" + " " * 16000 + "x",
    "src\\My App" + " " * 16000 + "\\a.cs",
    "`src/My App/a.cs" + " " * 16000 + "&x`",
    "src/a.b" + " .b" * 16000,
    "src" + "\\" * 16000,
])
def test_long_runs_in_a_path_with_spaces_are_parsed_quickly(text):
    started = time.perf_counter()
    code_places(text)
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize("marker, region", [
    (" line 3", {"startLine": 3}),
    (" (line 3)", {"startLine": 3}),
    (", lines 3 to 9", {"startLine": 3}),
    (" (at line 33)", {"startLine": 33}),
    ("  lines: 7", {"startLine": 7}),
    (" on lines 4-5", {"startLine": 4, "endLine": 5}),
    (":12", {"startLine": 12}),
    (":12:5", {"startLine": 12, "startColumn": 5}),
    ("#L12", {"startLine": 12}),
])
def test_line_markers_after_a_path(marker, region):
    assert code_places("src/app.py" + marker) == [("src/app.py", region)]


@pytest.mark.parametrize("location, expected", [
    ("`src/My App/main.cs:12`", [("src/My%20App/main.cs", 12, None)]),
    ("'src/My App/main.cs:12'", [("src/My%20App/main.cs", 12, None)]),
    ('"src/My App/main.cs:12"', [("src/My%20App/main.cs", 12, None)]),
    ("`src/My App/main.cs`", [("src/My%20App/main.cs", None, None)]),
    ("login() in `src/My App/main.cs:12-14`, reached from `src/app.py:3`", [
        ("src/My%20App/main.cs", 12, 14), ("src/app.py", 3, None)]),
    ("`src/app.py and src/lib.py:12`", [("src/app.py", None, None), ("src/lib.py", 12, None)]),
    ("`src/My App/main.cs#L12`", [("src/My%20App/main.cs", 12, None)]),
    ("`C:\\My App\\main.cs:5`", [("file:///C:/My%20App/main.cs", 5, None)]),
    ("`src\\My App\\main.cs:5`", [("src/My%20App/main.cs", 5, None)]),
])
def test_quoted_paths_keep_their_spaces(location, expected):
    assert _places(location) == expected


LOCATIONS = [
    ("packages/web/src/App.tsx:10:4", [("packages/web/src/App.tsx", 10, None)]),
    ("UserController.getUser() at src/UserController.java:88", [("src/UserController.java", 88, None)]),
    ("src/a.py:1-3; src/b.py:7, 9", [("src/a.py", 1, 3), ("src/b.py", 7, None), ("src/b.py", 9, None)]),
    ("src/My App/main.cs (line 42)", [("src/My%20App/main.cs", 42, None)]),
    ("src/My App/main.cs:12 and src/lib.py:3", [("src/My%20App/main.cs", 12, None), ("src/lib.py", 3, None)]),
    ("src/Node.js App/main.js:5", [("src/Node.js%20App/main.js", 5, None)]),
    ("src/R & D/main.cs:5", [("src/R%20%26%20D/main.cs", 5, None)]),
    ("src/app.py calls src/lib.py:3", [("src/app.py", None, None), ("src/lib.py", 3, None)]),
    ("src/app.py handles v2.0, src/b.py:3", [("src/app.py", None, None), ("src/b.py", 3, None)]),
    ("src/a.py, api/users handled by src/db.py:7", [("src/a.py", None, None), ("src/db.py", 7, None)]),
    ("C:\\Program Files (x86)\\App\\main.cs:5", [("file:///C:/Program%20Files%20%28x86%29/App/main.cs", 5, None)]),
    ("`D:\\work\\api\\db.py#L7-L9`", [("file:///D:/work/api/db.py", 7, 9)]),
    ("'src/a.py' and \"src/b.py:4\"", [("src/a.py", None, None), ("src/b.py", 4, None)]),
    ("The secret is logged in src/log.py.", [("src/log.py", None, None)]),
    ("The key is in src/config.py:9.", [("src/config.py", 9, None)]),
    ("src/My App/main.cs.", [("src/My%20App/main.cs", None, None)]),
    ("src/app.py: missing check on line 4", [("src/app.py", None, None)]),
    (".github/workflows/ci.yml:17", [(".github/workflows/ci.yml", 17, None)]),
    ("Dockerfile", [("Dockerfile", None, None)]),
    ("Dockerfile:3", [("Dockerfile", 3, None)]),
    ("README.md", []),
    ("POST /api/users", []),
    ("POST /api/users (src/routes/users.ts:44)", [("src/routes/users.ts", 44, None)]),
    ("GET https://acme.test/a.php:3", []),
    ("db.acme.test:5432", []),
    ("10.0.0.5:22 and 10.0.0.6:22", []),
]


@pytest.mark.parametrize("location, expected", LOCATIONS)
def test_locations_as_a_review_writes_them(location, expected):
    assert _places(location) == expected


@pytest.mark.parametrize("separator", [" & ", ", ", "; ", " and ", " or "])
@pytest.mark.parametrize("quote", ["`", "'", '"', ""])
def test_a_list_of_files_stays_apart(separator, quote):
    assert _places(f"{quote}src/app.py{separator}src/lib.py:12{quote}") == [
        ("src/app.py", None, None), ("src/lib.py", 12, None)]
    assert _places(f"{quote}src/My App/a.cs{separator}src/Your App/b.cs:12{quote}") == [
        ("src/My%20App/a.cs", None, None), ("src/Your%20App/b.cs", 12, None)]


@pytest.mark.parametrize("location", [
    "https://acme.test:8443/api/search", "https://acme.test/item.php?id=1", "acme.test:443", "10.0.0.5:22",
    "localhost:6379", "[::1]:80", "10.0.0.5:8080/press", "acme.test:8080/index.php", "acme.test/index.php",
    "/api/search", "/item.php?id=1", "/uploads/shell.php", "/images/", "22/tcp", "dns", "/src", "/src/api/",
    "Node.js session handling", "src/**/*.php", "/src/../etc/passwd:3", "src/app.py:0", "",
])
def test_a_location_that_is_not_a_file_has_no_physical_location(location):

    result = _run([_finding(location=location)])["results"][0]
    assert all("physicalLocation" not in loc for loc in result["locations"])
    assert [loc["message"]["text"] for loc in result["locations"]] == ([location] if location else [])


def test_the_recorded_location_text_is_kept_in_the_properties():
    text = "/src/api/UserController.php:85 (getUser)"
    assert _run([_finding(location=text)])["results"][0]["properties"]["location"] == text


def test_sarif_names_the_redcell_version(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.20.0")
    assert _run([_finding()])["tool"]["driver"]["version"] == "0.20.0"


# ---- SARIF CVSS vector and references ----

def test_sarif_carries_vector_and_references():
    refs = ["https://nvd.nist.gov/vuln/detail/CVE-2021-44228", "https://logging.apache.org/security"]
    run = _run([_finding(cwe=None, title="Log4Shell", cvss_vector=VECTOR, references=refs)])
    props = run["results"][0]["properties"]
    assert props["cvssVector"] == VECTOR
    assert props["references"] == refs
    rule = run["tool"]["driver"]["rules"][0]
    assert rule["helpUri"] == refs[0]
    assert rule["properties"]["references"] == refs


@pytest.mark.parametrize("other", [
    "https://example.com is the vendor",
    "https:///advisory",
    "https://:443/advisory",
    "https://user@/advisory",
    "https://[::1/advisory",
])
def test_sarif_help_link_is_the_first_reference_that_is_a_url(other):
    refs = ["RFC 6265 section 5.3", other, "https://example.com/advisory"]
    run = _run([_finding(cwe=None, title="Weak cookie", references=refs)])
    rule = run["tool"]["driver"]["rules"][0]
    assert rule["helpUri"] == "https://example.com/advisory"
    assert rule["properties"]["references"] == refs


def test_sarif_has_no_help_link_when_no_reference_is_a_url():
    refs = ["RFC 6265 section 5.3", "OWASP ASVS 3.4"]
    run = _run([_finding(cwe=None, title="Weak cookie", references=refs)])
    rule = run["tool"]["driver"]["rules"][0]
    assert "helpUri" not in rule
    assert rule["properties"]["references"] == refs


def test_cwe_rule_links_to_mitre_and_keeps_references_in_properties():
    run = _run([_finding(references=["https://example.test/advisory"])])
    rule = run["tool"]["driver"]["rules"][0]
    assert rule["helpUri"] == "https://cwe.mitre.org/data/definitions/89.html"
    assert rule["properties"]["references"] == ["https://example.test/advisory"]


def test_sarif_structure_is_valid_2_1_0():
    doc = build_sarif([
        _finding(id="a", location="src/app.py:42:7", cvss_vector=VECTOR, references=["https://x.test"]),
        _finding(id="b", cwe=None, title="Weak TLS", location="acme.test:443"),
        _finding(id="c", cwe=None, title="Weak TLS", location="", cvss=0.0),
    ])
    assert set(doc) == {"$schema", "version", "runs"}
    run = doc["runs"][0]
    rule_ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert len(rule_ids) == len(run["tool"]["driver"]["rules"])
    for rule in run["tool"]["driver"]["rules"]:
        assert isinstance(rule["id"], str) and rule["id"]
        assert isinstance(rule["shortDescription"]["text"], str)
        assert rule["defaultConfiguration"]["level"] in {"none", "note", "warning", "error"}
        assert isinstance(rule.get("helpUri", ""), str)
        float(rule["properties"]["security-severity"])
    for res in run["results"]:
        assert res["ruleId"] in rule_ids
        assert res["level"] in {"none", "note", "warning", "error"}
        assert isinstance(res["message"]["text"], str)
        for loc in res["locations"]:
            phys = loc.get("physicalLocation")
            if phys is None:
                assert isinstance(loc["message"]["text"], str)
                continue
            assert isinstance(phys["artifactLocation"]["uri"], str)
            if "region" in phys:
                assert phys["region"]["startLine"] >= 1
                assert phys["region"].get("startColumn", 1) >= 1
    json.dumps(doc)


def test_shared_rule_takes_the_highest_cvss():
    run = _run([_finding(id="a", cvss=5.0), _finding(id="b", cvss=9.1)])
    assert run["tool"]["driver"]["rules"][0]["properties"]["security-severity"] == "9.1"


@pytest.mark.parametrize("severities, level", [
    (["info", "critical"], "error"),
    (["critical", "info"], "error"),
    (["low", "medium"], "warning"),
    (["medium", "low"], "warning"),
])
def test_shared_rule_takes_the_highest_level(severities, level):
    run = _run([_finding(id=str(i), severity=severity, cvss=0.0) for i, severity in enumerate(severities)])
    rules = run["tool"]["driver"]["rules"]
    assert [rule["defaultConfiguration"]["level"] for rule in rules] == [level]


# ---- JSON export ----

def _export(findings, kind="code"):
    session = SimpleNamespace(client="Acme", name="Acme review", scope=["*"], targets=["repo"])
    return build_json_export(
        report_ref="RC-1", title="T", kind=kind, generated_at="2026-12-18T00:00:00Z",
        session=session, findings=findings, hosts=[], loot=[], intel_entities=[],
        narrative={"executive_summary": "x"})


def test_json_export_has_schema_version_kind_and_counts():
    doc = _export([
        _finding(id="a", severity="critical", status="verified"),
        _finding(id="b", severity="high", status="candidate"),
        _finding(id="c", severity="high", status="verified"),
        _finding(id="d", severity="info", status="inconclusive"),
    ], kind="code")
    assert doc["schemaVersion"] == 1
    assert doc["kind"] == "code"
    counts = doc["counts"]
    assert counts["findings"] == 4
    assert counts["hosts"] == 0 and counts["loot"] == 0 and counts["intel"] == 0
    assert counts["bySeverity"] == {"critical": 1, "high": 2, "medium": 0, "low": 0, "info": 1}
    assert counts["byStatus"] == {"verified": 2, "candidate": 1, "inconclusive": 1}
    json.dumps(doc)


def test_json_export_findings_carry_vector_references_and_citation():
    doc = _export([_finding(cvss_vector=VECTOR, references=["https://x.test"]), _finding(id="b")])
    first, second = doc["findings"]
    assert first["cvssVector"] == VECTOR
    assert first["references"] == ["https://x.test"]
    assert first["cwe"] == "CWE-89" and first["cweValidated"] is True and first["cweName"]
    assert second["cvssVector"] is None
    assert second["references"] == []


def test_json_export_with_no_findings():
    doc = _export([])
    assert doc["counts"]["findings"] == 0
    assert doc["counts"]["bySeverity"]["critical"] == 0
    assert doc["counts"]["byStatus"] == {}


# ---- nuclei parser ----

def _nuclei(info):
    return json.dumps({"template-id": "t", "matched-at": "https://t/x", "info": info})


def test_nuclei_carries_vector_and_reference_list():
    refs = [f"https://ref.test/{i}" for i in range(14)]
    f = webscan.parse_nuclei_jsonl(_nuclei({
        "name": "Log4j", "severity": "critical", "reference": refs + [refs[0], "", None],
        "classification": {"cvss-metrics": VECTOR, "cvss-score": 10.0}}))[0]
    assert f["cvss_vector"] == VECTOR
    assert f["references"] == refs[:10]


def test_nuclei_normalizes_a_string_reference():
    f = webscan.parse_nuclei_jsonl(_nuclei({
        "name": "Panel", "severity": "low", "reference": " https://ref.test/a "}))[0]
    assert f["references"] == ["https://ref.test/a"]
    assert "cvss_vector" not in f


def test_nuclei_without_reference_or_vector_omits_them():
    f = webscan.parse_nuclei_jsonl(_nuclei({"name": "Panel", "severity": "low"}))[0]
    assert "references" not in f
    assert "cvss_vector" not in f


def test_normalize_references_handles_odd_input():
    assert normalize_references(None) == []
    assert normalize_references(42) == []
    assert normalize_references("a") == ["a"]
    assert normalize_references(["a", "a", " b ", None, ""]) == ["a", "b"]


# ---- evidence image selection ----

def test_select_evidence_images_filters_and_caps():
    files = [
        SimpleNamespace(content_type="image/png", size=100, filename="1.png"),
        SimpleNamespace(content_type="text/plain", size=100, filename="log.txt"),
        SimpleNamespace(content_type="image/jpeg", size=50 * 1024 * 1024, filename="huge.jpg"),
        SimpleNamespace(content_type="IMAGE/JPEG", size=10, filename="2.jpg"),
        SimpleNamespace(content_type="image/png", size=10, filename="3.png"),
        SimpleNamespace(content_type="image/png", size=10, filename="4.png"),
    ]
    assert [f.filename for f in select_evidence_images(files)] == ["1.png", "2.jpg", "3.png"]


# ---- PDF ----

def _png(w=320, h=180, fmt="PNG"):
    buf = BytesIO()
    PILImage.new("RGB", (w, h), (200, 16, 46)).save(buf, format=fmt)
    return buf.getvalue()


def _ctx(findings, **extra):
    ctx = {
        "title": "Acme Review", "company": "REDCELL", "classification": "CONFIDENTIAL",
        "report_id": "RPT-1", "generated_at": "2026-12-18T00:00:00Z", "contact": None,
        "session": SimpleNamespace(client="Acme", name="Acme", targets=["repo"], scope=[], roe=None),
        "findings": findings,
        "narrative": {"executive_summary": "s", "posture": "p", "overview": "o", "methodology": "m"},
        "kind": "code",
    }
    ctx.update(extra)
    return ctx


def test_pdf_renders_with_vector_references_and_images():
    f = _finding(location="src/app.py:42", cvss_vector=VECTOR,
                 references=["https://x.test/a", "https://x.test/b"])
    images = {"finding-1": [("shot.png", _png()), ("tall.jpg", _png(200, 3000, "JPEG")),
                            ("broken.png", b"not an image"), ("extra.png", _png())]}
    data = build_pdf(_ctx([f], evidence_images=images))
    assert data[:5] == b"%PDF-"
    assert b"/Subtype /Image" in data


def test_pdf_renders_without_the_new_fields():
    data = build_pdf(_ctx([_finding()]))
    assert data[:5] == b"%PDF-"
    assert b"/Subtype /Image" not in data


def test_pdf_skips_images_that_fail_to_load():
    data = build_pdf(_ctx([_finding()], evidence_images={"finding-1": [("bad.png", b"\x89PNG junk")]}))
    assert data[:5] == b"%PDF-"
    assert b"/Subtype /Image" not in data


def _evidence_boxes(finding, entries=None):
    block = pdf_mod._finding_detail(pdf_mod._styles(), finding, {}, evidence_entries=entries)
    return [html.unescape(b.text.replace("<br/>", "\n")).replace("\xa0", " ")
            for b in block if getattr(b, "style", None) and b.style.name == "rc_evidence"]


def test_pdf_builds_when_the_evidence_is_taller_than_a_page():
    listing = "\n".join(f"file{i:03d}.txt" for i in range(90))
    assert len(listing) < 1600
    data = build_pdf(_ctx([_finding(evidence_request="ls /srv", evidence_response=listing)]))
    assert data[:5] == b"%PDF-"


def test_pdf_builds_when_the_captured_traffic_is_taller_than_a_page():
    entry = SimpleNamespace(method="GET", url="https://acme.test/", request_headers="\n".join(f"X-{i:02d}: a" for i in range(80)),
                            request_body=None, response_headers=None, response_body=None)
    data = build_pdf(_ctx([_finding()], evidence_map={"finding-1": [entry]}))
    assert data[:5] == b"%PDF-"


def test_a_long_request_does_not_push_the_response_out_of_the_evidence():
    request = "GET /x HTTP/1.1\nCookie: " + "a" * 1700
    box, = _evidence_boxes(_finding(evidence_request=request, evidence_response="HTTP/1.1 200 OK\n\nuid=0(root)"))
    assert "uid=0(root)" in box
    assert "[truncated, " in box
    assert box.startswith("GET /x HTTP/1.1")


def test_a_long_response_keeps_the_request_and_marks_the_cut():
    box, = _evidence_boxes(_finding(evidence_request="GET /x", evidence_response="r" * 3000))
    assert box.startswith("GET /x\n\n")
    assert box.count("[truncated, ") == 1
    assert len(box) < 1700


def test_evidence_short_enough_is_not_marked_as_cut():
    box, = _evidence_boxes(_finding(evidence_request="a" * 800, evidence_response="b" * 800))
    assert "truncated" not in box


def test_evidence_keeps_its_indentation_line_breaks_and_punctuation():
    code = "def f():\n    return a\n  , b\n\tdone \u201cquoted\u201d \u2014 x"
    box, = _evidence_boxes(_finding(evidence_request="GET /x", evidence_response=code))
    assert box == "GET /x\n\n" + code.replace("\t", "    ")


def test_captured_traffic_keeps_its_text_and_marks_every_cut_part():
    entry = SimpleNamespace(method="POST", url="https://acme.test/login", request_headers="Host: acme.test\n  , x",
                            request_body="b" * 700, response_headers=None, response_body="uid=0(root)")
    box, = _evidence_boxes(_finding(), [entry])
    assert "Request Headers:\nHost: acme.test\n  , x" in box
    assert "uid=0(root)" in box
    assert box.count("[truncated, 100 more characters]") == 1


async def test_finding_create_stores_vector_and_references():
    from redcell_core.db import session_scope
    from redcell_core.models.session import Session
    from redcell_core.repositories import findings as findings_repo

    async with session_scope() as s:
        if await s.get(Session, "ses-evid") is None:
            s.add(Session(id="ses-evid", name="evidence-test", client="pytest", created_at="2026-01-01T00:00:00"))
            await s.flush()
        row = await findings_repo.create(s, {
            "session_id": "ses-evid", "title": "SQLi", "severity": "high", "location": "https://t/x",
            "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
            "references": ["https://a", "https://a", "", "https://b"],
        })
        bare = await findings_repo.create(s, {
            "session_id": "ses-evid", "title": "Bare", "severity": "low", "location": "https://t/y",
            "cvss_vector": None, "references": None,
        })
        assert row.cvss_vector.startswith("CVSS:3.1/")
        assert row.references == ["https://a", "https://b"]
        assert bare.cvss_vector is None and bare.references == []
