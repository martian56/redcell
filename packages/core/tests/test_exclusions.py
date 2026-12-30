from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from redcell_core.engine import scope
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.kinds import get_kind
from redcell_core.engine.planning import gate
from redcell_core.engine.planning import runner as planning_runner
from redcell_core.engine.run import gating
from redcell_core.engine.runner import LiveRunner


def _runner(exclusions, **attrs):
    r = LiveRunner(bus=None, run_id="run-exclusions")
    r.kind = "network"
    r._kindspec = get_kind("network")
    r.exclusions = list(exclusions)
    events: list[str] = []

    async def event(_source, _kind, text):
        events.append(text)

    async def hint(*_args):
        return None

    r._event = event
    r._hint_panel = hint
    for name, value in attrs.items():
        setattr(r, name, value)
    return r, events


def _saved_session(monkeypatch, module, session):
    @asynccontextmanager
    async def no_db():
        yield None

    async def get(_s, _sid):
        return session

    monkeypatch.setattr(module, "session_scope", no_db)
    monkeypatch.setattr(module.sessions_repo, "get", get)


class _Browser:
    def __init__(self, result=None):
        self.result = result or {}
        self.opened: list[str] = []
        self.evaluated: list[str] = []

    def set_owner(self, _owner):
        return None

    async def open(self, url):
        self.opened.append(url)
        return {"ok": True, "url": url, **self.result}

    async def click(self, _selector):
        return {"ok": True, **self.result}

    async def location(self):
        return {"ok": True, "url": "https://app.example.com/"}

    async def evaluate(self, expression, _origin):
        self.evaluated.append(expression)
        return {"ok": True}


@pytest.fixture
def agent_owns_browser(monkeypatch):
    async def owner(_sid):
        return "agent"

    monkeypatch.setattr("redcell_core.engine.run.browser_mobile.steer.get_browser_owner", owner)


@pytest.mark.parametrize("command", [
    "cat intranet",
    "grep intranet results.txt 2>/dev/null",
    "grep intranet results.txt | head -5",
])
def test_reading_local_files_is_not_contact_with_an_excluded_host(command):
    assert scope.excluded_in_command(command, ["intranet"]) == []


@pytest.mark.parametrize("command", [
    "cat intranet; curl http://other",
    "grep intranet hosts.txt | xargs nmap",
    "grep intranet hosts.txt > picked.txt",
    "cat <(curl intranet)",
    "head < /dev/tcp/intranet/80",
    "echo intranet | nmap -iL -",
    "smbclient //intranet/share",
    "mysql -hintranet",
    "socat - TCP:intranet:80",
    "bash -c 'exec 3<>/dev/tcp/intranet/443'",
    "python3 -c 'import socket; socket.create_connection((\"intranet\", 80))'",
])
def test_commands_that_can_reach_an_excluded_host_are_caught(command):
    assert "intranet" in scope.excluded_in_command(command, ["intranet"])


@pytest.mark.parametrize("target", ["10.0.0.5/1abc", "10.5", "0x0a.0.0.5", "012.0.0.5", "http://10.5/"])
def test_other_spellings_of_an_excluded_address_are_excluded(target):
    assert scope.is_excluded(target, ["10.0.0.5"])
    assert not scope.is_excluded(target, ["10.0.0.6"])


@pytest.mark.parametrize("exclusion, host", [("10.0-1.0-128.1", "10.1.128.1"), ("dev", "app.dev"),
                                             ("*.internal", "api.internal"), ("10.0.0.0/24", "10.0.0.9")])
def test_planning_and_the_run_agree_on_an_exclusion(exclusion, host):
    named = gate.Named()
    named.add_values([host])
    named.exclude_values([exclusion])
    assert scope.is_excluded(host, [exclusion])
    assert named.hosts == set()
    again = gate.Named.from_json(named.to_json())
    again.add_values([host])
    assert again.hosts == set()


async def test_an_exclusion_saved_during_the_run_is_enforced_at_once(monkeypatch):
    session = SimpleNamespace(exclusions=[])
    _saved_session(monkeypatch, gating, session)
    r, _ = _runner([], session_id="ses-1")
    assert await r._scope_block("https://admin.example.com") is None
    session.exclusions = ["admin.example.com:8443"]
    assert "excluded" in (await r._scope_block("https://admin.example.com"))["error"]
    assert "excluded" in (await r._command_scope_block("curl https://admin.example.com/"))["error"]


async def test_a_list_of_targets_with_an_excluded_host_is_refused():
    r, _ = _runner(["admin.example.com"])
    assert await r._scope_block("http://app.example.com,http://admin.example.com")


async def test_metasploit_host_options_are_checked_whatever_their_name():
    r, _ = _runner(["10.0.0.5"])
    for options in ({"Rhosts": "10.0.0.5"}, {"RHOSTS": "10.0.0.6", "RHOST": "10.0.0.5"}, {"VHOST": "10.0.0.5"}):
        res = await r._run_msf_run({"module": "auxiliary/scanner/http/http_version", "options": options})
        assert "excluded" in res["error"]


async def test_a_cleanup_check_does_not_request_an_excluded_url():
    async def never(_command):
        raise AssertionError("the URL was requested")

    r, _ = _runner(["admin.example.com"], _exec=never)
    assert await r._http_status("https://admin.example.com/x.php") == 0


async def test_a_caught_shell_is_held_to_the_exclusions():
    r, _ = _runner(["10.0.0.5"])
    assert await r._excluded_shell_block(SimpleNamespace(remote_addr="10.0.0.5:51234", host=""))
    assert await r._excluded_shell_block(SimpleNamespace(remote_addr="10.0.0.6:51234", host="")) is None


@pytest.mark.parametrize("landed", [
    {"url": "https://admin.example.com/login"},
    {"url": "https://app.example.com/", "redirects": [{"url": "https://admin.example.com/sso"}]},
])
async def test_the_browser_leaves_an_excluded_page_it_was_sent_to(agent_owns_browser, landed):
    r, events = _runner(["admin.example.com"])
    r._browser = _Browser(landed)
    res = await r._dispatch_browser("browser_click", {"selector": "a"})
    assert res["ok"] is False and "excluded" in res["error"]
    assert r._browser.opened == ["about:blank"]
    assert any("left an excluded page" in e for e in events)


async def test_a_page_script_cannot_call_an_excluded_host(agent_owns_browser):
    r, _ = _runner(["admin.example.com"])
    r._browser = _Browser()
    res = await r._dispatch_browser("browser_eval", {"expression": "fetch('https://admin.example.com/api')"})
    assert res["ok"] is False and "excluded" in res["error"]
    assert r._browser.evaluated == []


def _planner(monkeypatch, exclusions):
    session = SimpleNamespace(exclusions=list(exclusions))
    _saved_session(monkeypatch, planning_runner, session)
    r = planning_runner.PlanningRunner(object(), "run-plan")
    r.session_id = "ses-1"
    r._snap = {"scope": ["*.acme.com"], "targets": ["https://app.acme.com", "https://admin.acme.com"],
               "exclusions": list(exclusions), "roe": "Do not touch old.acme.com."}
    r._rebuild_named()

    async def event(*_args):
        return None

    r._event = event
    return r, session


async def test_removing_an_exclusion_during_a_planning_turn_frees_the_host(monkeypatch):
    r, session = _planner(monkeypatch, ["admin.acme.com"])
    assert "admin.acme.com" not in r._named.hosts
    session.exclusions = []
    await r._refresh_exclusions()
    assert "admin.acme.com" in r._named.hosts
    assert "old.acme.com" in r._named.excluded_hosts
    assert r._snap["exclusions"] == ["admin.acme.com"]


async def test_an_exclusion_saved_while_a_probe_waits_stops_it(monkeypatch):
    r, session = _planner(monkeypatch, [])
    ran: list[str] = []

    class Backend:
        async def run(self, command, on_output=None):
            ran.append(command)
            return ExecResult(exit_code=0, output="")

    async def vpn_wait(_command):
        session.exclusions = ["admin.acme.com"]
        return None

    async def acquire(*_args):
        return None

    r.backend, r._probe_ready = Backend(), True
    r._vpn_gate, r._governor_acquire = vpn_wait, acquire
    res = await r.dispatch("port_check", {"host": "admin.acme.com"})
    assert "excluded" in res["error"]
    assert ran == []
