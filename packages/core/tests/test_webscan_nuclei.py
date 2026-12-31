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


def test_parser_includes_extracted_request_and_response():
    line = json.dumps({
        "template-id": "exposed-version",
        "matched-at": "https://t/",
        "info": {"name": "Exposed Version", "severity": "info"},
        "request": "GET / HTTP/1.1",
        "response": "HTTP/1.1 200",
        "extracted-results": ["1.2"],
    })
    f = webscan.parse_nuclei_jsonl(line)[0]
    assert "exposed-version" in f["evidence"]
    assert "Extracted:\n1.2" in f["evidence"]
    assert "Request:\nGET / HTTP/1.1" in f["evidence"]
    assert "Response:\nHTTP/1.1 200" in f["evidence"]


def test_parser_omits_missing_evidence_sections():
    with_template = json.dumps({
        "template-id": "t-only",
        "matched-at": "https://t/",
        "info": {"name": "Template Only", "severity": "info"},
    })
    f1 = webscan.parse_nuclei_jsonl(with_template)[0]
    assert f1["evidence"] == "Flagged by nuclei template `t-only`."
    assert "Request:" not in f1["evidence"]
    assert "Response:" not in f1["evidence"]
    assert "Extracted:" not in f1["evidence"]

    empty = json.dumps({
        "matched-at": "https://t/",
        "info": {"name": "No Evidence", "severity": "info"},
    })
    f2 = webscan.parse_nuclei_jsonl(empty)[0]
    assert "evidence" not in f2


def test_parser_truncates_long_response():
    long_resp = "HTTP/1.1 200 OK\r\n\r\n" + ("x" * 10000)
    line = json.dumps({
        "template-id": "big-resp",
        "matched-at": "https://t/",
        "info": {"name": "Big Response", "severity": "low"},
        "response": long_resp,
    })
    f = webscan.parse_nuclei_jsonl(line)[0]
    assert "HTTP/1.1 200 OK" in f["evidence"]
    assert "truncated" in f["evidence"]
    assert len(f["evidence"]) < 3000


def test_parser_strips_nul_bytes_from_evidence():
    line = json.dumps({
        "template-id": "nul-test",
        "matched-at": "https://t/",
        "info": {"name": "NUL Test", "severity": "low"},
        "request": "GET /a\x00b HTTP/1.1",
        "response": "HTTP/1.1 200\x00 OK",
        "extracted-results": ["\x00", "val\x00ue"],
    })
    f = webscan.parse_nuclei_jsonl(line)[0]
    assert "\x00" not in f["evidence"]
    assert "Extracted:\nvalue" in f["evidence"]
    assert "Request:\nGET /ab HTTP/1.1" in f["evidence"]
    assert "Response:\nHTTP/1.1 200 OK" in f["evidence"]
