"""Hard-coded secret detection for code reviews (issue #309).

Fake secrets are assembled at runtime from fragments so this test file does not
itself contain a literal secret for credential scanners to flag.
"""

from redcell_core.engine import secrets_scan as ss

FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
FAKE_GH = "ghp_" + "a" * 36
FAKE_PW_LINE = "password = " + '"' + "hunter2hunter2" + '"'


def test_command_targets_path_and_skips_vendor_dirs():
    cmd = ss.build_grep_command("/src")
    assert cmd.startswith("grep -rEniI")
    assert "--exclude-dir=node_modules" in cmd
    assert "/src" in cmd


def test_command_quotes_a_hostile_path():
    cmd = ss.build_grep_command("/src; rm -rf /")
    assert "rm -rf /" not in cmd.replace("'/src; rm -rf /'", "")


def test_classify_prefers_specific_patterns():
    assert ss.classify(FAKE_AWS) == "AWS access key id"
    assert ss.classify("token = " + '"' + FAKE_GH + '"') == "GitHub token"
    assert ss.classify(FAKE_PW_LINE) == "Assigned secret"
    assert ss.classify("nothing here") == "Possible secret"


def test_parse_dedupes_by_file_and_line():
    line = 'API_KEY = "' + FAKE_AWS + '"'
    out = (
        f"src/config.py:12:{line}\n"
        f"src/config.py:12:{line}\n"
        'src/app.js:3:const pw = "supersecretvalue"\n'
        "garbage line without colon number\n"
    )
    hits = ss.parse_grep_hits(out)
    assert len(hits) == 2
    assert hits[0] == {
        "file": "src/config.py", "line": 12, "kind": "AWS access key id", "snippet": line,
    }
    assert hits[1]["file"] == "src/app.js" and hits[1]["line"] == 3


def test_parse_respects_max_hits():
    out = "\n".join(f"f{i}.py:{i}:{FAKE_PW_LINE}" for i in range(50))
    assert len(ss.parse_grep_hits(out, max_hits=10)) == 10
