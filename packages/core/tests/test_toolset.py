"""Unit tests for the structured tool integrations (issue #5): nmap/nuclei/ffuf/
gobuster parsers, command builders, and the runner dispatch that records hosts
and findings. No real tools or container."""

import pytest
from redcell_core.engine.msf import build_msf_run, parse_msf_search, valid_module
from redcell_core.engine.nmap import build_nmap_command, parse_nmap_xml
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.tools import EXECUTOR_TOOLS
from redcell_core.engine.webscan import (
    build_ffuf_command,
    parse_ffuf_json,
    parse_gobuster_text,
    parse_nuclei_jsonl,
)

NMAP_XML = """<?xml version="1.0"?>
<nmaprun>
  <host>
    <status state="up"/>
    <address addr="10.0.0.5" addrtype="ipv4"/>
    <hostnames><hostname name="web.local"/></hostnames>
    <ports>
      <port protocol="tcp" portid="80"><state state="open"/><service name="http" product="nginx" version="1.18.0"/></port>
      <port protocol="tcp" portid="443"><state state="open"/><service name="https" product="nginx"/></port>
      <port protocol="tcp" portid="22"><state state="closed"/><service name="ssh"/></port>
    </ports>
  </host>
  <host>
    <status state="down"/>
    <address addr="10.0.0.6" addrtype="ipv4"/>
  </host>
</nmaprun>"""

NUCLEI_JSONL = (
    '{"template-id":"tech-detect","info":{"name":"nginx","severity":"info"},"host":"https://x","matched-at":"https://x"}\n'
    '{"template-id":"cve-x","info":{"name":"SQL Injection","severity":"high",'
    '"classification":{"cwe-id":["CWE-89"],"cvss-score":8.2}},"matched-at":"https://x/search"}\n'
)

FFUF_JSON = '{"results":[{"url":"https://x/admin","status":301,"length":178},{"url":"https://x/login","status":200,"length":540}]}'

GOBUSTER = "/admin (Status: 301) [Size: 178]\n/login (Status: 200) [Size: 540]\n"

MSF_SEARCH = """Matching Modules
================
   #  Name                                              Rank
   -  ----                                              ----
   0  exploit/multi/http/struts2_content_type_ognl      excellent
   1  auxiliary/scanner/http/apache_normalize_path_rce  normal
"""


class _Res:
    def __init__(self, output: str, exit_code: int = 0) -> None:
        self.output = output
        self.exit_code = exit_code


class FakeBackend:
    def __init__(self, output: str = "", exit_code: int = 0) -> None:
        self.commands: list[str] = []
        self.output = output
        self.exit_code = exit_code

    async def run(self, cmd: str, **kw):
        self.commands.append(cmd)
        return _Res(self.output, self.exit_code)


# ---- parsers ----

def test_parse_nmap_xml():
    hosts = parse_nmap_xml(NMAP_XML)
    assert len(hosts) == 1  # the down host is excluded
    h = hosts[0]
    assert h["ip"] == "10.0.0.5"
    assert {p["port"] for p in h["ports"]} == {80, 443}  # closed port excluded
    assert any(p["version"] == "nginx 1.18.0" for p in h["ports"])


def _assumed_up(address: str, port_state: str) -> str:
    return (f'<host><status state="up" reason="user-set"/><address addr="{address}" addrtype="ipv4"/>'
            f'<ports><port protocol="tcp" portid="22"><state state="{port_state}"/></port></ports></host>')


def test_a_range_scan_keeps_only_assumed_hosts_with_an_open_port():
    hosts = [_assumed_up("10.0.0.1", "filtered"), _assumed_up("10.0.0.2", "open"), _assumed_up("10.0.0.3", "closed")]
    assert [h["ip"] for h in parse_nmap_xml(f"<nmaprun>{''.join(hosts)}</nmaprun>")] == ["10.0.0.2"]


def test_a_range_scan_keeps_a_host_that_answered_without_open_ports():
    answered = _assumed_up("10.0.0.1", "closed").replace("user-set", "arp-response")
    assert [h["ip"] for h in parse_nmap_xml(f"<nmaprun>{answered}{_assumed_up('10.0.0.2', 'filtered')}</nmaprun>")] == [
        "10.0.0.1"]


def test_a_range_scan_keeps_an_assumed_host_that_ran_out_of_time():
    slow = _assumed_up("10.0.0.1", "filtered").replace("<host>", '<host timedout="true">')
    hosts = parse_nmap_xml(f"<nmaprun>{slow}{_assumed_up('10.0.0.2', 'filtered')}</nmaprun>")
    assert [(h["ip"], h["timed_out"]) for h in hosts] == [("10.0.0.1", True)]


def test_a_single_scanned_address_is_kept_without_open_ports():
    assert [h["ip"] for h in parse_nmap_xml(f"<nmaprun>{_assumed_up('10.0.0.1', 'filtered')}</nmaprun>")] == ["10.0.0.1"]


def test_parse_nmap_xml_tolerates_garbage():
    assert parse_nmap_xml("not xml") == []


def test_parse_nmap_xml_skips_mac_address_before_ipv4():
    xml = """<nmaprun><host><status state="up"/>
    <address addr="52:54:00:12:34:56" addrtype="mac"/>
    <address addr="10.0.0.7" addrtype="ipv4"/>
    </host></nmaprun>"""
    hosts = parse_nmap_xml(xml)
    assert hosts[0]["ip"] == "10.0.0.7"


def test_parse_nmap_xml_ipv6_only_host():
    xml = """<nmaprun><host><status state="up"/>
    <address addr="fe80::1" addrtype="ipv6"/>
    </host></nmaprun>"""
    hosts = parse_nmap_xml(xml)
    assert hosts[0]["ip"] == "fe80::1"


def test_parse_nmap_xml_keeps_udp_open_filtered_and_drops_filtered_tcp():
    xml = """<nmaprun><host><status state="up"/>
    <address addr="10.0.0.9" addrtype="ipv4"/>
    <ports>
    <port protocol="udp" portid="161"><state state="open|filtered"/></port>
    <port protocol="tcp" portid="22"><state state="filtered"/><service name="ssh"/></port>
    </ports>
    </host></nmaprun>"""
    hosts = parse_nmap_xml(xml)
    assert hosts[0]["ports"] == [
        {"port": 161, "protocol": "udp", "service": "", "version": ""},
    ]


@pytest.mark.parametrize("attributes,service", [
    ('name="http" tunnel="ssl"', "https"),
    ('name="https" tunnel="ssl"', "https"),
    ('name="imap" tunnel="ssl"', "ssl/imap"),
    ('name="unknown" tunnel="ssl"', "ssl/unknown"),
    ('name="http"', "http"),
])
def test_parse_nmap_xml_shows_tls_in_the_service_name(attributes, service):
    xml = f"""<nmaprun><host><status state="up"/>
    <address addr="10.0.0.9" addrtype="ipv4"/>
    <ports><port protocol="tcp" portid="8443"><state state="open"/><service {attributes} product="nginx"/></port></ports>
    </host></nmaprun>"""
    assert parse_nmap_xml(xml)[0]["ports"] == [
        {"port": 8443, "protocol": "tcp", "service": service, "version": "nginx"},
    ]


def test_parse_nmap_xml_empty_and_truncated_reports():
    assert parse_nmap_xml("") == []
    assert parse_nmap_xml("<nmaprun><host>") == []


def test_build_nmap_command_quotes_and_flags():
    cmd = build_nmap_command("10.0.0.5; rm -rf /", ports="80,443", service_detection=True, scripts=True)
    assert "-oX" in cmd and "-sV" in cmd and "-sC" in cmd and "-p" in cmd
    assert "'10.0.0.5; rm -rf /'" in cmd  # target quoted, injection neutralized


def test_parse_nuclei_jsonl():
    fs = parse_nuclei_jsonl(NUCLEI_JSONL)
    assert len(fs) == 2
    hi = next(f for f in fs if f["severity"] == "high")
    assert hi["cvss"] == 8.2 and hi["cwe"] == "CWE-89" and hi["location"] == "https://x/search"


def test_parse_ffuf_json():
    rs = parse_ffuf_json(FFUF_JSON)
    assert len(rs) == 2 and rs[0]["status"] == 301 and rs[0]["url"].endswith("/admin")


def _ffuf_vhost_command(monkeypatch, url: str) -> str:
    monkeypatch.setattr("redcell_core.engine.webscan.secrets.token_hex", lambda _n: "aabbccddeeff0011")
    return build_ffuf_command(url, vhost=True)


def test_build_ffuf_vhost_plain_host(monkeypatch):
    assert _ffuf_vhost_command(monkeypatch, "https://example.com") == (
        "(ffuf -u https://example.com -H 'Host: FUZZ.example.com' -w /usr/share/wordlists/dirb/common.txt "
        "-mc 200,204,301,302,307,401,403,405 -of json -o /tmp/rc-ffuf-aabbccddeeff0011.json -s "
        ">/tmp/rc-ffuf-aabbccddeeff0011.log 2>&1; code=$?; if [ $code -eq 0 ]; then "
        "cat /tmp/rc-ffuf-aabbccddeeff0011.json || code=1; else tail -c 2000 /tmp/rc-ffuf-aabbccddeeff0011.log; fi; "
        "rm -f /tmp/rc-ffuf-aabbccddeeff0011.json /tmp/rc-ffuf-aabbccddeeff0011.log; exit $code)"
    )


def test_build_ffuf_vhost_url_with_path(monkeypatch):
    assert _ffuf_vhost_command(monkeypatch, "https://example.com/app/") == (
        "(ffuf -u https://example.com/app -H 'Host: FUZZ.example.com' -w /usr/share/wordlists/dirb/common.txt "
        "-mc 200,204,301,302,307,401,403,405 -of json -o /tmp/rc-ffuf-aabbccddeeff0011.json -s "
        ">/tmp/rc-ffuf-aabbccddeeff0011.log 2>&1; code=$?; if [ $code -eq 0 ]; then "
        "cat /tmp/rc-ffuf-aabbccddeeff0011.json || code=1; else tail -c 2000 /tmp/rc-ffuf-aabbccddeeff0011.log; fi; "
        "rm -f /tmp/rc-ffuf-aabbccddeeff0011.json /tmp/rc-ffuf-aabbccddeeff0011.log; exit $code)"
    )


def test_build_ffuf_vhost_url_with_port(monkeypatch):
    assert _ffuf_vhost_command(monkeypatch, "https://example.com:8443") == (
        "(ffuf -u https://example.com:8443 -H 'Host: FUZZ.example.com:8443' -w /usr/share/wordlists/dirb/common.txt "
        "-mc 200,204,301,302,307,401,403,405 -of json -o /tmp/rc-ffuf-aabbccddeeff0011.json -s "
        ">/tmp/rc-ffuf-aabbccddeeff0011.log 2>&1; code=$?; if [ $code -eq 0 ]; then "
        "cat /tmp/rc-ffuf-aabbccddeeff0011.json || code=1; else tail -c 2000 /tmp/rc-ffuf-aabbccddeeff0011.log; fi; "
        "rm -f /tmp/rc-ffuf-aabbccddeeff0011.json /tmp/rc-ffuf-aabbccddeeff0011.log; exit $code)"
    )


@pytest.mark.parametrize("url, header", [
    ("example.com", "Host: FUZZ.example.com"),
    ("example.com/app", "Host: FUZZ.example.com"),
    ("10.0.0.5:8080", "Host: FUZZ.10.0.0.5:8080"),
    ("example.com/app?next=https://other.example", "Host: FUZZ.example.com"),
])
def test_build_ffuf_vhost_url_without_scheme(monkeypatch, url, header):
    assert f"-H '{header}'" in _ffuf_vhost_command(monkeypatch, url)


def test_build_ffuf_vhost_url_with_login(monkeypatch):
    url = "https://" + ":".join(("user", "pass")) + "@example.com/app"
    command = _ffuf_vhost_command(monkeypatch, url)
    assert f"ffuf -u {url} -H 'Host: FUZZ.example.com' " in command


def test_build_ffuf_vhost_url_with_path_and_port(monkeypatch):
    assert _ffuf_vhost_command(monkeypatch, "https://example.com:8443/app/") == (
        "(ffuf -u https://example.com:8443/app -H 'Host: FUZZ.example.com:8443' -w /usr/share/wordlists/dirb/common.txt "
        "-mc 200,204,301,302,307,401,403,405 -of json -o /tmp/rc-ffuf-aabbccddeeff0011.json -s "
        ">/tmp/rc-ffuf-aabbccddeeff0011.log 2>&1; code=$?; if [ $code -eq 0 ]; then "
        "cat /tmp/rc-ffuf-aabbccddeeff0011.json || code=1; else tail -c 2000 /tmp/rc-ffuf-aabbccddeeff0011.log; fi; "
        "rm -f /tmp/rc-ffuf-aabbccddeeff0011.json /tmp/rc-ffuf-aabbccddeeff0011.log; exit $code)"
    )


def test_parse_gobuster_text():
    rs = parse_gobuster_text(GOBUSTER)
    assert len(rs) == 2 and rs[0]["path"] == "/admin" and rs[0]["status"] == 301


def test_parse_msf_search():
    assert parse_msf_search(MSF_SEARCH) == [
        "exploit/multi/http/struts2_content_type_ognl",
        "auxiliary/scanner/http/apache_normalize_path_rce",
    ]


def test_valid_module():
    assert valid_module("auxiliary/scanner/http/http_version")
    assert not valid_module("../../etc/passwd")
    assert not valid_module("; ls")


def test_build_msf_run_quotes_script():
    cmd = build_msf_run("auxiliary/scanner/http/http_version", {"RHOSTS": "10.0.0.5"})
    assert "http_version" in cmd and "RHOSTS" in cmd and cmd.startswith("msfconsole -q -x ")


# ---- runner dispatch ----

def _runner(output="", exit_code=0):
    r = LiveRunner(bus=None, run_id="run-1")
    r.backend = FakeBackend(output, exit_code)
    return r


async def test_run_nmap_records_hosts(monkeypatch):
    r = _runner(NMAP_XML)
    recorded: list[dict] = []

    async def fake_host(a, **kw):
        recorded.append(a)

    monkeypatch.setattr(r, "_record_host", fake_host)
    out = await r._run_nmap({"target": "10.0.0.5", "service_detection": True})
    assert out["ok"] and out["hosts_up"] == 1 and out["open_ports"] == 2
    assert recorded and recorded[0]["ip"] == "10.0.0.5" and recorded[0]["source"] == "nmap"
    assert any("-sV" in c for c in r.backend.commands)


async def test_run_nmap_returns_what_the_scripts_found(monkeypatch):
    r = _runner("""<nmaprun><host><status state="up"/><address addr="10.0.0.5" addrtype="ipv4"/><ports>
      <port protocol="tcp" portid="8443"><state state="open"/><service name="http" product="nginx"/>
        <script id="http-title" output="&#xa;Admin login"/><script id="http-headers" output="%s"/></port>
      <port protocol="tcp" portid="22"><state state="open"/><service name="ssh"/></port>
    </ports><hostscript><script id="smb-os-discovery" output="Windows 10"/></hostscript></host></nmaprun>""" % ("x" * 900))

    async def fake_host(a, **kw):
        pass

    monkeypatch.setattr(r, "_record_host", fake_host)
    [host] = (await r._run_nmap({"target": "10.0.0.5", "scripts": True}))["hosts"]
    assert host["scripts"] == [{"id": "smb-os-discovery", "output": "Windows 10"}]
    web, ssh = host["ports"]
    assert web["scripts"][0] == {"id": "http-title", "output": "Admin login"}
    assert web["scripts"][1]["output"] == "x" * 500 + "\n[shortened, 400 more characters]"
    assert "scripts" not in ssh


async def test_run_nmap_keeps_script_results_past_the_summary_limits(monkeypatch):
    def host(last: int, ports: int, script: str = "") -> str:
        rows = "".join(f'<port protocol="tcp" portid="{n}"><state state="open"/>{script if n == ports else ""}</port>'
                       for n in range(1, ports + 1))
        return f'<host><status state="up"/><address addr="10.0.0.{last}" addrtype="ipv4"/><ports>{rows}</ports></host>'

    found = '<script id="http-title" output="Admin login"/>'
    r = _runner(f"<nmaprun>{host(1, 25, found)}{''.join(host(n, 1) for n in range(2, 23))}{host(23, 1, found)}</nmaprun>")

    async def fake_host(a, **kw):
        pass

    monkeypatch.setattr(r, "_record_host", fake_host)
    hosts = (await r._run_nmap({"target": "10.0.0.0/24", "scripts": True}))["hosts"]
    assert [h["ip"] for h in hosts] == [f"10.0.0.{n}" for n in [*range(1, 21), 23]]
    assert [p["port"] for p in hosts[0]["ports"]] == [*range(1, 21), 25]
    assert hosts[0]["ports"][-1]["scripts"] == hosts[-1]["ports"][0]["scripts"] == [{"id": "http-title", "output": "Admin login"}]


async def test_run_nmap_on_a_range_records_only_hosts_that_are_there(monkeypatch):
    r = _runner(f"<nmaprun>{_assumed_up('10.0.0.1', 'filtered')}{_assumed_up('10.0.0.2', 'open')}</nmaprun>")
    recorded: list[dict] = []

    async def fake_host(a, **kw):
        recorded.append(a)

    monkeypatch.setattr(r, "_record_host", fake_host)
    out = await r._run_nmap({"target": "10.0.0.0/30"})
    assert out["ok"] and out["hosts_up"] == 1 and out["open_ports"] == 1
    assert [h["ip"] for h in recorded] == ["10.0.0.2"]


async def test_run_nuclei_records_findings(monkeypatch):
    r = _runner(NUCLEI_JSONL)
    recorded: list[dict] = []

    async def fake_finding(a):
        recorded.append(a)

    monkeypatch.setattr(r, "_record_finding", fake_finding)
    out = await r._run_nuclei({"target": "https://x"})
    assert out["findings"] == 2
    assert any(f.get("cvss") == 8.2 for f in recorded)


async def test_run_web_discover_returns_paths():
    r = _runner(FFUF_JSON)
    out = await r._run_web_discover({"url": "https://x"})
    assert out["found"] == 2 and any(res["status"] == 301 for res in out["results"])


async def test_run_web_discover_names_the_virtual_hosts():
    hit = '{"input":{"FUZZ":"%s"},"status":200,"length":50,"url":"https://example.com","host":"%s.example.com"}'
    report = '{"results":[' + ",".join(hit % (name, name) for name in ("dev", "api")) + "]}"
    out = await _runner(report)._run_web_discover({"url": "https://example.com", "mode": "vhost"})
    assert out["results"] == [
        {"host": f"{name}.example.com", "url": "https://example.com", "status": 200, "length": 50}
        for name in ("dev", "api")]
    out = await _runner(report)._run_web_discover({"url": "https://example.com"})
    assert all("host" not in res for res in out["results"])


async def test_run_msf_search_parses_modules():
    r = _runner(MSF_SEARCH)
    out = await r._run_msf_search({"query": "struts"})
    assert out["count"] == 2
    assert "exploit/multi/http/struts2_content_type_ognl" in out["modules"]


async def test_run_msf_run_rejects_bad_module():
    r = _runner("done")
    assert "error" in await r._run_msf_run({"module": "; rm -rf /"})
    ok = await r._run_msf_run({"module": "auxiliary/scanner/http/http_version",
                               "options": {"RHOSTS": "10.0.0.5"}})
    assert ok["ok"] and any("RHOSTS" in c for c in r.backend.commands)


async def test_dispatch_toolset_unknown():
    r = _runner()
    assert "error" in await r._dispatch_toolset("nope", {})


@pytest.mark.parametrize("target,ipv6", [
    ("2001:db8::1", True), ("2001:db8::/120", True), ("10.0.0.5", False), ("example.com", False),
])
def test_build_nmap_command_adds_6_only_for_ipv6(target, ipv6):
    assert ("-6" in build_nmap_command(target).split()) is ipv6


@pytest.mark.parametrize("count", [3, 100])
async def test_run_osint_subdomains_within_limit(monkeypatch, count):
    lines = [f"s{i}.example.com" for i in range(count)]
    r = _runner("\n".join(lines))
    recorded: list[dict] = []

    async def fake_host(a, **kw):
        recorded.append(a)

    monkeypatch.setattr(r, "_record_host", fake_host)
    out = await r._run_osint_subdomains({"domain": "example.com"})
    assert out["ok"] is True
    assert out["subdomains"] == count
    assert out["recorded"] == count
    assert len(recorded) == count
    assert len(out["sample"]) == min(count, 40)
    assert "not_recorded" not in out
    assert "note" not in out


async def test_run_osint_subdomains_reports_unrecorded_hosts(monkeypatch):
    lines = [f"s{i}.example.com" for i in range(150)]
    r = _runner("\n".join(lines))
    recorded: list[dict] = []

    async def fake_host(a, **kw):
        recorded.append(a)

    monkeypatch.setattr(r, "_record_host", fake_host)
    out = await r._run_osint_subdomains({"domain": "example.com"})
    assert out["ok"] is True
    assert out["subdomains"] == 150
    assert out["recorded"] == 100
    assert out["not_recorded"] == 50
    assert len(recorded) == 100
    assert recorded[0]["host"] == "s0.example.com"
    assert recorded[-1]["host"] == "s99.example.com"
    assert len(out["sample"]) == 40
    assert "100 of 150" in out["note"]
    assert "50 were not recorded" in out["note"]


async def test_run_osint_subdomains_partial_failure_reports_limit(monkeypatch):
    lines = [f"s{i}.example.com" for i in range(150)]
    r = _runner("\n".join(lines), exit_code=1)
    recorded: list[dict] = []

    async def fake_host(a, **kw):
        recorded.append(a)

    monkeypatch.setattr(r, "_record_host", fake_host)
    out = await r._run_osint_subdomains({"domain": "example.com"})
    assert "error" in out
    assert out["partial_subdomains"] == 150
    assert out["recorded"] == 100
    assert out["not_recorded"] == 50
    assert len(recorded) == 100
    assert "100 of 150" in out["note"]
    assert "50 were not recorded" in out["note"]


def test_osint_subdomains_tool_description_names_limit():
    tool = next(t["function"] for t in EXECUTOR_TOOLS if t["function"]["name"] == "osint_subdomains")
    assert "100" in tool["description"]
    assert "records each" not in tool["description"]


def test_scan_secrets_tool_description_names_limit():
    tool = next(t["function"] for t in EXECUTOR_TOOLS if t["function"]["name"] == "scan_secrets")
    assert "30 hits" in tool["description"]
    assert "each hit" not in tool["description"]


async def test_run_secret_scan_reports_omitted_hits(monkeypatch):
    lines = [f"/src/f{i}.py:{i + 1}:match_{i:04d}" for i in range(45)]
    r = _runner("\n".join(lines), exit_code=0)
    recorded: list[dict] = []

    async def fake_finding(f, **kw):
        recorded.append(f)

    monkeypatch.setattr(r, "_record_finding", fake_finding)
    out = await r._run_secret_scan({"path": "/src"})
    assert out["ok"] is True
    assert out["secrets"] == 45
    assert out["recorded"] == 30
    assert out["not_recorded"] == 15
    assert len(recorded) == 30
    assert len(out["omitted"]) == 15
    assert out["omitted"][0] == "/src/f30.py:31"
    assert out["omitted"][-1] == "/src/f44.py:45"
    assert "30 of 45" in out["note"]
    assert "15 were not recorded" in out["note"]


async def test_run_secret_scan_lists_every_hit_the_scan_returned(monkeypatch):
    r = _runner("\n".join(f"/src/f{i}.py:{i + 1}:match_{i:04d}" for i in range(150)), exit_code=0)

    async def fake_finding(f, **kw):
        return {"recorded": True}

    monkeypatch.setattr(r, "_record_finding", fake_finding)
    out = await r._run_secret_scan({"path": "/src"})
    assert (out["secrets"], out["recorded"], out["not_recorded"]) == (150, 30, 120)
    assert out["omitted"][-1] == "/src/f149.py:150"


async def test_run_secret_scan_within_limit_has_no_omitted_note(monkeypatch):
    lines = [f"/src/f{i}.py:{i + 1}:match_{i:04d}" for i in range(30)]
    r = _runner("\n".join(lines), exit_code=0)
    recorded: list[dict] = []

    async def fake_finding(f, **kw):
        recorded.append(f)

    monkeypatch.setattr(r, "_record_finding", fake_finding)
    out = await r._run_secret_scan({"path": "/src"})
    assert out["secrets"] == 30
    assert out["recorded"] == 30
    assert len(recorded) == 30
    assert "not_recorded" not in out
    assert "omitted" not in out
    assert "note" not in out


async def test_run_secret_scan_counts_accepted_findings_when_rejected(monkeypatch):
    lines = [f"/src/f{i}.py:{i + 1}:match_{i:04d}" for i in range(2)]
    r = _runner("\n".join(lines), exit_code=0)
    calls = 0

    async def fake_partial(f, **kw):
        nonlocal calls
        calls += 1
        return {"recorded": False, "duplicate": True} if calls == 2 else {"recorded": True}

    monkeypatch.setattr(r, "_record_finding", fake_partial)
    out = await r._run_secret_scan({"path": "/src"})
    assert out["secrets"] == 2
    assert out["recorded"] == 1
    assert out["not_recorded"] == 1
    assert "omitted" not in out
    assert "1 was skipped" in out["note"]

    many = [f"/src/f{i}.py:{i + 1}:match_{i:04d}" for i in range(35)]
    r2 = _runner("\n".join(many), exit_code=0)
    calls = 0

    async def fake_capped(f, **kw):
        nonlocal calls
        calls += 1
        return {"recorded": False, "rollup": True} if calls in (2, 5) else {"recorded": True}

    monkeypatch.setattr(r2, "_record_finding", fake_capped)
    out2 = await r2._run_secret_scan({"path": "/src"})
    assert out2["secrets"] == 35
    assert out2["recorded"] == 28
    assert out2["not_recorded"] == 7
    assert len(out2["omitted"]) == 5
    assert "2 skipped" in out2["note"]
    assert "5 omitted" in out2["note"]


async def test_run_secret_scan_reports_when_scan_limit_is_truncated(monkeypatch):
    lines = [f"/src/f{i}.py:{i + 1}:match_{i:04d}" for i in range(201)]
    r = _runner("\n".join(lines), exit_code=0)

    async def fake_finding(f, **kw):
        return {"recorded": True}

    monkeypatch.setattr(r, "_record_finding", fake_finding)
    out = await r._run_secret_scan({"path": "/src"})
    assert out["ok"] is True
    assert out["secrets"] == 200
    assert out["recorded"] == 30
    assert out["not_recorded"] == 170
    assert out["truncated"] is True
    assert len(out["omitted"]) == 170
    assert "lower bounds" in out["note"]
    assert "narrower path" in out["note"]
