"""Proxy capture from run_command lines (issue #418)."""

from contextlib import asynccontextmanager

import pytest
from redcell_core.engine.run import recording
from redcell_core.engine.run.recording import MAX_REQUESTS_PER_COMMAND, RecordingMixin, http_requests


def _reqs(command):
    return [(r["method"], r["url"], r["body"]) for r in http_requests(command)]


def test_cookie_jar_then_curl():
    cmd = ("SID=$(grep PHPSESSID /tmp/jar.txt | awk '{print $7}'); "
           "curl -s -b \"PHPSESSID=$SID\" http://localhost:8081/vulnerabilities/exec/")
    assert _reqs(cmd) == [("GET", "http://localhost:8081/vulnerabilities/exec/", None)]


def test_sed_then_curl():
    cmd = ("sed -i 's/\\tsecurity\\tlow$/\\tsecurity\\tmedium/' /tmp/jar.txt; "
           "curl -s -b /tmp/jar.txt http://localhost:8081/vulnerabilities/sqli/")
    assert _reqs(cmd) == [("GET", "http://localhost:8081/vulnerabilities/sqli/", None)]


def test_token_fetch_inside_substitution_then_login():
    cmd = ("rm -f /tmp/jar.txt; TOKEN=$(curl -s -c /tmp/jar.txt http://localhost:8081/login.php | "
           "grep -oP \"user_token' value='\\K[^']+\"); curl -s -b /tmp/jar.txt -c /tmp/jar.txt "
           "-d \"username=admin&password=password&Login=Login&user_token=$TOKEN\" http://localhost:8081/login.php")
    found = http_requests(cmd)
    assert [(r["method"], r["url"], r["nested"]) for r in found] == [
        ("GET", "http://localhost:8081/login.php", True),
        ("POST", "http://localhost:8081/login.php", False),
    ]
    assert found[1]["body"] == "username=admin&password=password&Login=Login&user_token=$TOKEN"


def test_plain_single_curl():
    assert _reqs("curl -s http://t.example/") == [("GET", "http://t.example/", None)]
    assert _reqs("curl -sk 'https://t.example/a?b=1&c=2'") == [("GET", "https://t.example/a?b=1&c=2", None)]


def test_loop_body_and_variables():
    cmd = "for p in admin login backup; do curl -s -o /dev/null -w '%{http_code}\\n' http://t.example/$p; done"
    assert _reqs(cmd) == [("GET", "http://t.example/$p", None)]
    assert _reqs("for h in a b; do curl -s http://$h.t.example/; done") == []
    assert _reqs("curl -s \"http://${HOST}:8080/\"") == []
    assert _reqs("curl -s \"http://t.example/item?id=$ID\"") == [("GET", "http://t.example/item?id=$ID", None)]


def test_no_curl():
    assert http_requests("nmap -sV 10.0.0.5") == []
    assert http_requests("echo http://t.example/ > urls.txt") == []
    assert http_requests("nikto -h http://t.example") == []
    assert http_requests("") == []


def test_option_values_are_not_the_url():
    cmd = "curl -s -H 'Referer: http://x/' -e http://ref.example/ -x http://proxy:8080 http://t.example/real"
    assert _reqs(cmd) == [("GET", "http://t.example/real", None)]
    assert _reqs("curl -x http://proxy:8080 -e http://ref/") == []
    assert _reqs("curl --proxy=http://proxy:8080 --referer http://r/ http://t.example/") == [
        ("GET", "http://t.example/", None)]


def test_url_option():
    assert _reqs("curl -s --url http://t.example/u") == [("GET", "http://t.example/u", None)]
    assert _reqs("curl -s --url=https://t.example/v") == [("GET", "https://t.example/v", None)]


@pytest.mark.parametrize("command,method,body", [
    ("curl -X PUT -d x http://t/a", "PUT", "x"),
    ("curl -XDELETE http://t/a", "DELETE", None),
    ("curl --request patch http://t/a", "PATCH", None),
    ("curl -d 'a=1' -d 'b=2' http://t/a", "POST", "a=1&b=2"),
    ("curl --data-urlencode q=x http://t/a", "POST", "q=x"),
    ("curl -F 'f=@x.txt' http://t/a", "POST", "f=@x.txt"),
    ("curl --json '{}' http://t/a", "POST", "{}"),
    ("curl -sI http://t/a", "HEAD", None),
    ("curl --head http://t/a", "HEAD", None),
    ("curl -G http://t/a", "GET", None),
    ("curl -T f.txt http://t/a", "PUT", None),
    ("curl -sSkd 'x=1' http://t/a", "POST", "x=1"),
    ("wget -qO- http://t/a", "GET", None),
    ("wget --post-data='u=a' http://t/a", "POST", "u=a"),
    ("wget --method=DELETE http://t/a", "DELETE", None),
    ("wget -O /tmp/x -U agent http://t/a", "GET", None),
])
def test_method_detection(command, method, body):
    assert _reqs(command) == [(method, "http://t/a", body)]


@pytest.mark.parametrize("command,expected_url", [
    ("curl -G -d q=1 http://t.lab/search", "http://t.lab/search?q=1"),
    ("curl -G -d 'a=1' -d 'b=2' http://t.lab/search", "http://t.lab/search?a=1&b=2"),
    ("curl -G --data-urlencode 'q=1 or 1=1' http://t.lab/search", "http://t.lab/search?q=1%20or%201%3D1"),
    ("curl -G -d 'b=2' 'http://t.lab/search?a=1'", "http://t.lab/search?a=1&b=2"),
    ("curl --get --data-urlencode 'q=a&b' 'http://t.lab/search?x=1#top'", "http://t.lab/search?x=1&q=a%26b#top"),
    ("curl -G --data-urlencode q@params.txt http://t.lab/search", "http://t.lab/search?q=@params.txt"),
    ("curl -G --data-urlencode @params.txt http://t.lab/search", "http://t.lab/search?@params.txt"),
    ("curl -G --data-urlencode 'mail=a@b' http://t.lab/search", "http://t.lab/search?mail=a%40b"),
    ("curl -G -F q=value http://t.lab/search", "http://t.lab/search"),
    ("curl -G -F f=1 -d q=1 http://t.lab/search", "http://t.lab/search?q=1"),
    ("curl -G -d '' http://t.lab/search", "http://t.lab/search"),
    ("curl -G -d '' -d q=1 http://t.lab/search", "http://t.lab/search?q=1"),
    ("curl -G -d q=1 -d '' http://t.lab/search", "http://t.lab/search?q=1&"),
    ("curl -G -d q=2 'http://t.lab/search&'", "http://t.lab/search&?q=2"),
    ("curl -G -d q=2 'http://t.lab/search?a=1&'", "http://t.lab/search?a=1&q=2"),
    ("curl -G -d b=2 'http://t.lab/search?a=?'", "http://t.lab/search?a=?&b=2"),
])
def test_curl_get_appends_data_to_query(command, expected_url):
    assert _reqs(command) == [("GET", expected_url, None)]


def test_wrappers_and_shell_c():
    assert _reqs("sudo timeout 5 curl -s http://t/a") == [("GET", "http://t/a", None)]
    assert _reqs("bash -c 'curl -s http://t/a && curl -s http://t/b'") == [
        ("GET", "http://t/a", None), ("GET", "http://t/b", None)]
    assert _reqs("cat x | curl -s http://t/a | grep ok || curl http://t/b") == [
        ("GET", "http://t/a", None), ("GET", "http://t/b", None)]


def test_not_http_is_never_recorded():
    assert http_requests("curl -s ftp://t/a file:///etc/passwd") == []
    assert http_requests("curl -s localhost:8081/") == []


def test_quoted_operators_do_not_split():
    assert _reqs("curl -s -d 'a=1;b=2|c' http://t/a") == [("POST", "http://t/a", "a=1;b=2|c")]


def test_non_tokenisable_line_falls_back():
    assert _reqs("curl -s http://t/a; echo 'unterminated") == [("GET", "http://t/a", None)]
    assert _reqs("echo \"$(curl -s http://t/b") == [("GET", "http://t/b", None)]
    assert http_requests("echo 'nothing here") == []


def test_cap_per_command():
    cmd = "; ".join(f"curl -s http://t/{i}" for i in range(25))
    assert len(http_requests(cmd)) == MAX_REQUESTS_PER_COMMAND


class _Runner(RecordingMixin):
    session_id = "s-test"


def _capture_rows(monkeypatch):
    rows = []

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_create(s, sid, data):
        rows.append((sid, data))

    monkeypatch.setattr(recording, "session_scope", fake_scope)
    monkeypatch.setattr(recording.proxy_repo, "create_full", fake_create)
    return rows


async def test_capture_records_each_request(monkeypatch):
    rows = _capture_rows(monkeypatch)
    cmd = ("rm -f /tmp/jar.txt; TOKEN=$(curl -s -c /tmp/jar.txt http://localhost:8081/login.php | grep x); "
           "curl -s -b /tmp/jar.txt -d \"user_token=$TOKEN\" http://localhost:8081/login.php")
    await _Runner()._capture_traffic("run_command", {"command": cmd}, {"output": "Welcome"})
    assert [(d["method"], d["url"]) for _, d in rows] == [
        ("GET", "http://localhost:8081/login.php"), ("POST", "http://localhost:8081/login.php")]
    assert all(sid == "s-test" for sid, _ in rows)
    assert rows[0][1]["response_body"] is None
    assert rows[1][1]["response_body"] == "Welcome"
    assert rows[1][1]["length"] == "7"
    assert rows[1][1]["request_body"] == "user_token=$TOKEN"
    assert all(d["status"] == 0 and d["response_status"] == 0 for _, d in rows)


async def test_capture_single_curl_keeps_output(monkeypatch):
    rows = _capture_rows(monkeypatch)
    await _Runner()._capture_traffic("run_command", {"command": "curl -s http://t.example/"}, {"output": "<html>"})
    assert len(rows) == 1
    data = rows[0][1]
    assert (data["method"], data["url"], data["response_body"], data["status"]) == (
        "GET", "http://t.example/", "<html>", 0)


async def test_capture_skips_lines_without_requests(monkeypatch):
    rows = _capture_rows(monkeypatch)
    r = _Runner()
    await r._capture_traffic("run_command", {"command": "grep -r http /var/www"}, {"output": "x"})
    await r._capture_traffic("run_command", {"command": "SID=$(grep PHPSESSID /tmp/jar.txt)"}, {"output": ""})
    assert rows == []


async def test_capture_other_tools_unchanged(monkeypatch):
    rows = _capture_rows(monkeypatch)
    r = _Runner()
    await r._capture_traffic("browser_open", {"url": "http://t/"},
                             {"title": "Home", "status": 200, "headers": {"content-type": "text/html"}})
    await r._capture_traffic("nmap_scan", {"target": "10.0.0.5"}, {"ports": [22]})
    await r._capture_traffic("browser_open", {"url": ""}, {"title": "x"})
    assert [(d["method"], d["url"], d["status"], d["content_type"]) for _, d in rows] == [
        ("GET", "http://t/", 200, "text/html"), ("NMAP_SCAN", "10.0.0.5", 0, None)]
