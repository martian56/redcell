"""Nuclei template/tag selection and template provenance (issue #311)."""

import json
from types import SimpleNamespace

from redcell_core.engine import webscan
from redcell_core.engine.reporting.remediation import FIXES, remediation_for


def test_command_includes_severity_and_tags():
    cmd = webscan.build_nuclei_command("https://t", severity="high,critical", tags="cve,sqli")
    assert "-severity" in cmd and "high,critical" in cmd
    assert "-tags" in cmd and "cve,sqli" in cmd


def test_command_omits_unset_filters():
    cmd = webscan.build_nuclei_command("https://t")
    assert "-tags" not in cmd
    assert "-severity" not in cmd


def test_parser_records_template_and_remediation():
    line = json.dumps({
        "template-id": "CVE-2021-44228",
        "matched-at": "https://t/api",
        "info": {"name": "Log4j RCE", "severity": "critical",
                 "remediation": "Upgrade log4j.",
                 "classification": {"cwe-id": ["CWE-502"], "cvss-score": 10.0}},
    })
    f = webscan.parse_nuclei_jsonl(line, target="https://t")[0]
    assert f["title"] == "Log4j RCE"
    assert f["cwe"] == "CWE-502"
    assert f["cvss"] == 10.0
    assert f["remediation"] == "Upgrade log4j."
    assert "CVE-2021-44228" in f["evidence"]


def test_parser_handles_no_remediation():
    line = json.dumps({
        "template-id": "http-missing-security-headers",
        "matched-at": "https://t/admin",
        "info": {"name": "HTTP Missing Security Headers", "severity": "info"},
    })
    f = webscan.parse_nuclei_jsonl(line)[0]
    assert "remediation" not in f
    assert "http-missing-security-headers" in f["evidence"]
    finding = SimpleNamespace(title=f["title"], cwe=f["cwe"], remediation=f.get("remediation"))
    assert remediation_for(finding) == FIXES["headers"]


def test_parser_names_the_matcher_in_the_title():
    base = {"template-id": "http-missing-security-headers", "matched-at": "https://x",
            "info": {"name": "HTTP Missing Security Headers", "severity": "info"}}
    lines = [{**base, "matcher-name": "x-frame-options"}, {**base, "matcher-name": "strict-transport-security"}, base]
    out = "\n".join(json.dumps(line) for line in lines)
    assert [f["title"] for f in webscan.parse_nuclei_jsonl(out)] == [
        "HTTP Missing Security Headers (x-frame-options)",
        "HTTP Missing Security Headers (strict-transport-security)",
        "HTTP Missing Security Headers",
    ]


def _match(**fields):
    return webscan.parse_nuclei_jsonl(json.dumps({
        "template-id": "tech-detect", "matched-at": "https://t", "info": {"name": "nginx"}, **fields}))[0]


def test_parser_keeps_the_proof_of_a_match():
    f = _match(**{"request": "GET / HTTP/1.1\r\nHost: t\r\n\r\n", "response": "HTTP/1.1 200 OK\r\n\r\nhi\x00",
                  "extracted-results": ["1.2", "1.3"]})
    assert f["evidence"] == (
        "Flagged by nuclei template `tech-detect`.\n\nExtracted:\n1.2\n1.3\n\n"
        "Request:\nGET / HTTP/1.1\r\nHost: t\n\nResponse:\nHTTP/1.1 200 OK\r\n\r\nhi")


def test_parser_handles_a_match_without_proof():
    assert _match()["evidence"] == "Flagged by nuclei template `tech-detect`."
    assert _match(**{"request": "", "response": None, "extracted-results": None})["evidence"] == _match()["evidence"]


def test_parser_shortens_a_long_response():
    evidence = _match(request="GET / HTTP/1.1", response="HTTP/1.1 200 OK " + "x" * 50000)["evidence"]
    assert "GET / HTTP/1.1" in evidence and "HTTP/1.1 200 OK" in evidence
    assert evidence.endswith("[shortened, 47016 more characters]")
    assert len(evidence) < 3500
