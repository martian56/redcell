"""Corpus loaders for ATT&CK, WSTG, ASVS and generic JSONL (issues #302, #303)."""

import json

from redcell_core import knowledge_corpus as kc
from redcell_core import knowledge_ingest
from redcell_core.cli import app
from typer.testing import CliRunner

STIX_BUNDLE = {
    "type": "bundle",
    "id": "bundle--1",
    "objects": [
        {
            "type": "attack-pattern",
            "id": "attack-pattern--a",
            "name": "PowerShell",
            "description": "Adversaries may abuse PowerShell (Citation: TechNet PowerShell) for execution. "
                           + "word " * 600,
            "kill_chain_phases": [{"kill_chain_name": "mitre-attack", "phase_name": "execution"}],
            "x_mitre_platforms": ["Windows"],
            "external_references": [
                {"source_name": "capec", "external_id": "CAPEC-1"},
                {"source_name": "mitre-attack", "external_id": "T1059.001",
                 "url": "https://attack.mitre.org/techniques/T1059/001"},
            ],
        },
        {
            "type": "attack-pattern",
            "id": "attack-pattern--b",
            "name": "Old Technique",
            "description": "Gone.",
            "revoked": True,
            "external_references": [{"source_name": "mitre-attack", "external_id": "T9999"}],
        },
        {
            "type": "intrusion-set",
            "id": "intrusion-set--c",
            "name": "APT Example",
            "external_references": [{"source_name": "mitre-attack", "external_id": "G0001"}],
        },
    ],
}

WSTG_CHECKLIST = {
    "categories": {
        "Information Gathering": {
            "id": "WSTG-INFO",
            "tests": [
                {
                    "name": "Conduct Search Engine Discovery Reconnaissance for Information Leakage",
                    "id": "WSTG-INFO-01",
                    "reference": "https://owasp.org/www-project-web-security-testing-guide/latest/x",
                    "objectives": [
                        "Identify what sensitive design and configuration information is exposed",
                        "Identify what sensitive information is exposed.",
                    ],
                },
                {"name": "No id here", "objectives": []},
                "not a dict",
            ],
        },
        "Broken": "nope",
    }
}

ASVS_ROWS = [
    {
        "chapter_id": "V2", "chapter_name": "Authentication", "section_id": "V2.1",
        "section_name": "Password Security", "req_id": "V2.1.1",
        "req_description": "Verify that user set passwords are at least 12 characters in length.",
        "level1": "\u2713", "level2": "\u2713", "level3": "\u2713", "cwe": "521",
    },
    {
        "Shortcode": "V5.1.1", "Description": "Verify that the application has defenses against HTTP parameter pollution.",
        "Chapter": "Validation", "Section": "Input Validation", "L1": "", "L2": "X", "L3": "X",
    },
    {"req_id": "V9.9.9"},
    {"req_description": "No id"},
]


class TestAttack:
    def test_only_live_techniques(self):
        records = kc.load_attack(STIX_BUNDLE)
        assert [r.external_id for r in records] == ["T1059.001"]

    def test_fields(self):
        r = kc.load_attack(STIX_BUNDLE)[0]
        assert r.source == "mitre-attack"
        assert r.license == kc.ATTACK_LICENSE
        assert r.url == "https://attack.mitre.org/techniques/T1059/001"
        assert r.tags == ["T1059.001", "execution", "Windows"]
        assert "Citation" not in r.body
        assert r.body.startswith("Adversaries may abuse PowerShell for execution.")
        assert len(r.body) <= kc.MAX_BODY + 3
        assert r.content.startswith("T1059.001 PowerShell: Adversaries")

    def test_malformed_input(self):
        assert kc.load_attack(None) == []
        assert kc.load_attack({"objects": "x"}) == []
        assert kc.load_attack([{"type": "attack-pattern", "name": "x", "external_references": None}]) == []


class TestWstg:
    def test_one_record_per_test(self):
        records = kc.load_wstg(WSTG_CHECKLIST)
        assert len(records) == 1
        r = records[0]
        assert r.external_id == "WSTG-INFO-01"
        assert r.url.startswith("https://owasp.org/")
        assert r.tags == ["WSTG-INFO-01", "Information Gathering", "WSTG-INFO"]
        assert r.body == ("Identify what sensitive design and configuration information is exposed. "
                          "Identify what sensitive information is exposed.")
        assert r.license == "CC BY-SA 4.0"

    def test_malformed_input(self):
        assert kc.load_wstg([]) == []
        assert kc.load_wstg({"categories": []}) == []


class TestAsvs:
    def test_both_key_spellings(self):
        records = kc.load_asvs(ASVS_ROWS)
        assert [r.external_id for r in records] == ["V2.1.1", "V5.1.1"]
        a, b = records
        assert a.title == "Password Security"
        assert set(["Authentication", "L1", "L2", "L3", "CWE-521"]) <= set(a.tags)
        assert b.title == "Input Validation"
        assert "L1" not in b.tags and {"L2", "L3", "Validation"} <= set(b.tags)
        assert a.content.startswith("V2.1.1 Password Security: Verify that")

    def test_wrapped_in_requirements_key(self):
        assert len(kc.load_asvs({"requirements": ASVS_ROWS})) == 2

    def test_nested_items(self):
        nested = {"Requirements": [{"Name": "Authentication", "Items": [{"Name": "Password Security", "Items": [
            {"Shortcode": "V2.1.1", "Description": "Verify passwords.", "L1": {"Required": True}},
        ]}]}]}
        r = kc.load_asvs(nested)[0]
        assert r.title == "Password Security"
        assert "Authentication" in r.tags and "L1" in r.tags

    def test_malformed_input(self):
        assert kc.load_asvs(None) == []
        assert kc.load_asvs("text") == []

    def test_flag_reads_required_spellings(self):
        assert kc._flag({"Required": True}) is True
        assert kc._flag({"required": "no"}) is False
        assert kc._flag("x") is True
        assert kc._flag(1) is True
        for value in ("-", "false", "", 0, None):
            assert kc._flag(value) is False

    def test_asvs_level_reads_the_spellings(self):
        assert kc._asvs_level({"L": 2}) == "L2"
        assert kc._asvs_level({"L": "L1"}) == "L1"
        assert kc._asvs_level({"level": "3"}) == "L3"
        assert kc._asvs_level({"L": "4"}) == ""
        assert kc._asvs_level({"L": True}) == ""
        assert kc._asvs_level({}) == ""


class TestJsonl:
    def test_skips_bad_lines(self):
        text = "\n".join([
            json.dumps({"id": "MASTG-TEST-0001", "title": "Local storage", "body": "Check it.",
                        "tags": ["android"], "url": "https://mas.owasp.org/x"}),
            "{not json",
            json.dumps({"title": "missing id"}),
            json.dumps([1, 2]),
            "",
        ])
        records = kc.load_jsonl(text, source="owasp-mastg", license="CC BY-SA 4.0")
        assert len(records) == 1
        r = records[0]
        assert (r.source, r.external_id, r.license) == ("owasp-mastg", "MASTG-TEST-0001", "CC BY-SA 4.0")
        assert r.tags == ["MASTG-TEST-0001", "android"]
        assert r.content == "MASTG-TEST-0001 Local storage: Check it."

    def test_accepts_line_iterable(self):
        lines = [json.dumps({"id": "X1", "title": "T"})]
        r = kc.load_jsonl(lines, source="custom")[0]
        assert r.content == "X1 T" and r.license is None

    def test_records_skipped_line_numbers(self):
        text = "\n".join([
            json.dumps({"id": "X1", "title": "T"}),
            "",
            "{not json",
            json.dumps({"id": "X2"}),
            json.dumps([1, 2]),
        ])
        skipped: list[int] = []
        records = kc.load_jsonl(text, source="custom", skipped=skipped)
        assert [r.external_id for r in records] == ["X1"]
        assert skipped == [3, 4, 5]

    def test_counts_lines_of_the_file_when_text_holds_other_line_separators(self):
        good = json.dumps({"id": "X1", "title": "one\u2028two"}, ensure_ascii=False)
        skipped: list[int] = []
        records = kc.load_jsonl(f"{good}\r\n{{not json\r\n", source="custom", skipped=skipped)
        assert [r.external_id for r in records] == ["X1"]
        assert skipped == [2]


class TestIngestJsonlCommand:
    def _run(self, tmp_path, monkeypatch, lines):
        ingested = []

        async def fake_ingest(records, embed=True):
            ingested.extend(records)
            return knowledge_ingest.IngestCounts()

        monkeypatch.setattr(knowledge_ingest, "ingest_records", fake_ingest)
        file = tmp_path / "data.jsonl"
        file.write_text("\n".join(lines), encoding="utf-8")
        result = CliRunner().invoke(app, ["knowledge", "ingest", "jsonl", "--file", str(file), "--source", "custom"])
        assert result.exit_code == 0, result.output
        return result.output, ingested

    def test_reports_skipped_lines(self, tmp_path, monkeypatch):
        good = json.dumps({"id": "X1", "title": "T"})
        output, ingested = self._run(tmp_path, monkeypatch, [good, "", "{not json", json.dumps({"id": "X2"})])
        assert "parsed 1 records from data.jsonl" in output
        assert "skipped 2 lines, first at line 3" in output
        assert [r.external_id for r in ingested] == ["X1"]

    def test_silent_when_nothing_skipped(self, tmp_path, monkeypatch):
        output, _ = self._run(tmp_path, monkeypatch, [json.dumps({"id": "X1", "title": "T"}), ""])
        assert "skipped" not in output
