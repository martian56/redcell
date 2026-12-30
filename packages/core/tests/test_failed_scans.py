"""A scan that failed is an error, not a clean target."""

import json
import re
import shutil
import subprocess

import pytest
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.nmap import parse_nmap_xml, scan_problem
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.webscan import build_ffuf_command
from test_toolset import FFUF_JSON, NMAP_XML, NUCLEI_JSONL

TIMED_OUT_HOST_BODY = (
    '<host timedout="true"><status state="up"/><address addr="10.0.0.9" addrtype="ipv4"/></host>'
    '<runstats><hosts up="2" down="0" total="2"/></runstats>')
TIMED_OUT_HOST = f'<?xml version="1.0"?>\n<nmaprun>{TIMED_OUT_HOST_BODY}</nmaprun>'
EMPTY_SCAN = '<?xml version="1.0"?>\n<nmaprun><runstats><hosts up="0" down="0" total="0"/></runstats></nmaprun>'


class Backend:
    def __init__(self, code, output):
        self.result = ExecResult(exit_code=code, output=output)
        self.commands = []

    async def run(self, command, on_output=None):
        self.commands.append(command)
        return self.result


def _runner(code, output, monkeypatch):
    r = LiveRunner(bus=None, run_id="run-1")
    r.backend = Backend(code, output)
    recorded = []

    async def keep(item, *args, **kw):
        recorded.append(item)

    monkeypatch.setattr(r, "_record_host", keep)
    monkeypatch.setattr(r, "_record_finding", keep)
    return r, recorded


TOOLS = [("nmap_scan", {"target": "10.0.0.5"}), ("nuclei_scan", {"target": "http://x"}),
         ("web_discover", {"url": "http://x"})]


@pytest.mark.parametrize("tool,args", TOOLS)
@pytest.mark.parametrize("code,output,words", [
    (127, "sh: 1: tool: not found", "not installed"), (2, "bad flag -zz", "exited with code 2")])
async def test_a_non_zero_exit_is_an_error(monkeypatch, tool, args, code, output, words):
    r, _ = _runner(code, output, monkeypatch)
    out = await r._dispatch_toolset(tool, args)
    assert "ok" not in out and words in out["error"] and out["output"] == output


@pytest.mark.parametrize("tool,args", [TOOLS[0], TOOLS[2]])
async def test_an_unreadable_report_is_an_error(monkeypatch, tool, args):
    r, _ = _runner(0, "nothing useful", monkeypatch)
    assert "no readable report" in (await r._dispatch_toolset(tool, args))["error"]


async def test_a_target_nmap_could_not_resolve_is_an_error(monkeypatch):
    r, _ = _runner(0, f'Failed to resolve "nope.lan".\n{EMPTY_SCAN}', monkeypatch)
    assert "did not resolve" in (await r._run_nmap({"target": "nope.lan"}))["error"]


async def test_a_scan_where_every_host_timed_out_is_an_error(monkeypatch):
    r, _ = _runner(0, TIMED_OUT_HOST, monkeypatch)
    out = await r._run_nmap({"target": "10.0.0.5"})
    assert "ran out of time on every host" in out["error"] and "ok" not in out
    assert scan_problem(TIMED_OUT_HOST) and parse_nmap_xml(TIMED_OUT_HOST)[0]["timed_out"] is True


async def test_a_host_that_timed_out_is_named_next_to_one_that_finished(monkeypatch):
    mixed = NMAP_XML.replace("</nmaprun>", TIMED_OUT_HOST_BODY + "</nmaprun>")
    r, recorded = _runner(0, mixed, monkeypatch)
    out = await r._run_nmap({"target": "10.0.0.0/24"})
    assert out["ok"] is True and out["timed_out"] == ["10.0.0.9"] and "incomplete or unknown" in out["note"]
    assert out["open_ports"] == 2 and [h["timed_out"] for h in out["hosts"]] == [False, True]
    assert "fewer ports" in out["note"] and "more" not in out["note"]
    assert len(recorded) == 2


async def test_a_long_list_of_timed_out_hosts_is_capped_and_counted(monkeypatch):
    slow = "".join(f'<host timedout="true"><status state="up"/><address addr="10.0.1.{i}" addrtype="ipv4"/></host>'
                   for i in range(25))
    r, _ = _runner(0, NMAP_XML.replace("</nmaprun>", slow + "</nmaprun>"), monkeypatch)
    out = await r._run_nmap({"target": "10.0.0.0/16"})
    assert out["timed_out"] == [f"10.0.1.{i}" for i in range(20)]
    assert "these hosts and 5 more" in out["note"]


async def test_a_clean_scan_names_no_timed_out_host(monkeypatch):
    r, _ = _runner(0, NMAP_XML, monkeypatch)
    out = await r._run_nmap({"target": "10.0.0.5"})
    assert "timed_out" not in out and "note" not in out


async def test_what_a_failed_scan_did_find_is_kept(monkeypatch):
    r, recorded = _runner(1, NUCLEI_JSONL, monkeypatch)
    out = await r._run_nuclei({"target": "https://x"})
    assert "error" in out and len(recorded) == 2 and len(out["partial_findings"]) == 2


@pytest.mark.parametrize("tool,args,output", [
    (*TOOLS[0], NMAP_XML), (*TOOLS[1], ""), (*TOOLS[2], '{"results": []}'), (*TOOLS[2], FFUF_JSON)])
async def test_a_finished_scan_is_ok(monkeypatch, tool, args, output):
    r, _ = _runner(0, output, monkeypatch)
    assert (await r._dispatch_toolset(tool, args))["ok"] is True


def test_lines_around_the_xml_are_ignored():
    noisy = f"[proxychains] config file found\nWarning: slow\n{NMAP_XML}\nbye <x>"
    assert parse_nmap_xml(noisy) == parse_nmap_xml(NMAP_XML) and scan_problem(noisy) is None


def test_each_ffuf_run_has_its_own_file():
    paths = [set(re.findall(r"/tmp/rc-ffuf\S*?\.json", build_ffuf_command("http://x"))) for _ in range(2)]
    assert len(paths[0]) == len(paths[1]) == 1 and paths[0] != paths[1]


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("ffuf,code,shown", [
    ('while [ "$1" != "-o" ]; do shift; done; echo \'{"results": []}\' > "$2"', 0, '{"results": []}'),
    ("echo Encountered error; return 1", 1, "Encountered error"),
    ("return 0", 1, ""),
])
def test_the_command_reports_how_ffuf_ended(ffuf, code, shown):
    script = f"ffuf() {{ {ffuf}; }}; {build_ffuf_command('http://x')}"
    done = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == code and done.stdout.strip() == shown
    if shown.startswith("{"):
        assert json.loads(done.stdout) == {"results": []}


@pytest.mark.parametrize("code,output,words", [
    (127, "sh: 1: subfinder: not found", "not installed"), (1, "[FTL] could not run enumeration", "exited with code 1")])
async def test_a_failed_subdomain_search_is_an_error(monkeypatch, code, output, words):
    r, recorded = _runner(code, output, monkeypatch)
    out = await r._dispatch_toolset("osint_subdomains", {"domain": "example.com"})
    assert "ok" not in out and "subdomains" not in out and words in out["error"] and recorded == []


async def test_subdomains_found_before_a_failure_are_kept(monkeypatch):
    r, recorded = _runner(1, "a.example.com\nb.example.com\n[FTL] source timed out", monkeypatch)
    out = await r._run_osint_subdomains({"domain": "example.com"})
    assert "error" in out and out["partial_subdomains"] == 2 and len(recorded) == 2


async def test_a_finished_subdomain_search_is_ok(monkeypatch):
    r, recorded = _runner(0, "a.example.com\nb.example.com\n", monkeypatch)
    out = await r._run_osint_subdomains({"domain": "example.com"})
    assert out["ok"] is True and out["subdomains"] == 2 and len(recorded) == 2
