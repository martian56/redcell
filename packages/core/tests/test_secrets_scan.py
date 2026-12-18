"""Hard-coded secret detection for code reviews (issue #309)."""

from redcell_core.engine import secrets_scan as ss


def test_command_targets_path_and_skips_vendor_dirs():
    cmd = ss.build_grep_command("/src")
    assert cmd.startswith("grep -rEniI")
    assert "--exclude-dir=node_modules" in cmd
    assert "/src" in cmd


def test_command_quotes_a_hostile_path():
    cmd = ss.build_grep_command("/src; rm -rf /")
    assert "rm -rf /" not in cmd.replace("'/src; rm -rf /'", "")


def test_classify_prefers_specific_patterns():
    assert ss.classify("AKIAABCDEFGHIJKLMNOP") == "AWS access key id"
    assert ss.classify("token = \"ghp_" + "a" * 36 + "\"") == "GitHub token"
    assert ss.classify('password = "hunter2hunter2"') == "Assigned secret"
    assert ss.classify("nothing here") == "Possible secret"


def test_parse_dedupes_by_file_and_line():
    out = (
        "src/config.py:12:API_KEY = \"AKIAABCDEFGHIJKLMNOP\"\n"
        "src/config.py:12:API_KEY = \"AKIAABCDEFGHIJKLMNOP\"\n"
        "src/app.js:3:const pw = \"supersecretvalue\"\n"
        "garbage line without colon number\n"
    )
    hits = ss.parse_grep_hits(out)
    assert len(hits) == 2
    assert hits[0] == {
        "file": "src/config.py", "line": 12, "kind": "AWS access key id",
        "snippet": 'API_KEY = "AKIAABCDEFGHIJKLMNOP"',
    }
    assert hits[1]["file"] == "src/app.js" and hits[1]["line"] == 3


def test_parse_respects_max_hits():
    out = "\n".join(f"f{i}.py:{i}:password = \"longenoughsecret\"" for i in range(50))
    assert len(ss.parse_grep_hits(out, max_hits=10)) == 10
