import pytest
from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.engine.runner import LiveRunner


@pytest.mark.asyncio
async def test_scope_block_gates_targets():
    bus = Bus(settings.redis_url)
    await bus.connect()
    r = LiveRunner(bus=bus, run_id="run-scope")
    r.scope = ["*.example.com", "10.0.0.0/16"]
    try:
        assert await r._scope_block("https://api.example.com") is None
        assert await r._scope_block("10.0.5.5") is None
        blocked = await r._scope_block("http://evil.com")
        assert blocked is not None and "out of scope" in blocked["error"]
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_scope_block_unrestricted_when_scope_empty():
    bus = Bus(settings.redis_url)
    await bus.connect()
    r = LiveRunner(bus=bus, run_id="run-scope2")
    r.scope = []
    try:
        assert await r._scope_block("http://anything.example.org") is None
    finally:
        await bus.close()


def _quiet_runner(*, scope=None, targets=None, exclusions=None, kind="network"):
    from redcell_core.engine.kinds import get_kind

    r = LiveRunner(bus=None, run_id="run-excl")
    r.scope = list(scope or [])
    r.targets = list(targets or [])
    r.exclusions = list(exclusions or [])
    r.kind = kind
    r._kindspec = get_kind(kind)
    events: list[str] = []

    async def fake_event(source, typ, text):
        events.append(text)

    r._event = fake_event
    return r, events


@pytest.mark.asyncio
async def test_scope_block_enforces_exclusions_over_scope_and_ports():
    r, events = _quiet_runner(
        scope=["*.example.com", "admin.example.com"],
        targets=["https://admin.example.com:443"],
        exclusions=["http://admin.example.com:8443"],
    )
    blocked = await r._scope_block("https://admin.example.com:9000/panel")
    assert blocked is not None and "excluded" in blocked["error"]
    assert any("blocked excluded target" in e for e in events)
    assert await r._scope_block("https://app.example.com:8443") is None

    mapped, _ = _quiet_runner(scope=["10.0.0.0/16"], exclusions=["::ffff:10.0.0.0/120"])
    blocked_mapped = await mapped._scope_block("10.0.0.5")
    assert blocked_mapped is not None and "excluded" in blocked_mapped["error"]
    assert await mapped._scope_block("10.0.1.5") is None


@pytest.mark.asyncio
async def test_command_scope_block_enforces_exclusions_without_llm_or_kind_bypass():
    r, _ = _quiet_runner(
        scope=["*.example.com", "10.0.0.0/16"],
        exclusions=["admin.example.com:443", "10.0.0.5"],
    )

    async def always_allow(command, suspects):
        raise AssertionError("LLM scope judge must not run for excluded hosts")

    r._llm_scope_judge = always_allow
    blocked_web = await r._command_scope_block("curl -sk https://admin.example.com:9443/login")
    assert blocked_web is not None and "excluded" in blocked_web["error"]
    blocked_range = await r._command_scope_block("nmap -sV 10.0.0.0/24")
    assert blocked_range is not None and "excluded" in blocked_range["error"]
    assert await r._command_scope_block("curl -sk https://app.example.com:9443/") is None

    osint_runner, _ = _quiet_runner(scope=[], exclusions=["admin.example.com:8443"], kind="osint")
    blocked_osint = await osint_runner._command_scope_block("curl -s https://admin.example.com:443/")
    assert blocked_osint is not None and "excluded" in blocked_osint["error"]

    tokens_runner, _ = _quiet_runner(scope=["*.example.com"], exclusions=["intranet", "excluded.zip"])
    blocked_bare = await tokens_runner._command_scope_block("nmap -p 443 intranet")
    assert blocked_bare is not None and "excluded" in blocked_bare["error"]
    blocked_zip_nmap = await tokens_runner._command_scope_block("nmap excluded.zip")
    assert blocked_zip_nmap is not None and "excluded" in blocked_zip_nmap["error"]
    blocked_zip_curl = await tokens_runner._command_scope_block("curl excluded.zip")
    assert blocked_zip_curl is not None and "excluded" in blocked_zip_curl["error"]
    assert await tokens_runner._command_scope_block("nmap -p 443 app.example.com") is None


@pytest.mark.asyncio
async def test_browser_open_and_eval_refuse_excluded_urls():
    class FakeBrowser:
        def __init__(self, url: str):
            self.url = url
            self.calls: list[tuple] = []

        def set_owner(self, owner):
            pass

        async def open(self, url):
            self.calls.append(("open", url))
            return {"ok": True, "url": url}

        async def location(self):
            return {"ok": True, "url": self.url}

        async def evaluate(self, expression, origin):
            self.calls.append(("eval", expression, origin))
            return {"ok": True, "result": "1"}

    r, _ = _quiet_runner(scope=["*.example.com"], exclusions=["http://admin.example.com:8443"])
    r._browser = FakeBrowser("https://admin.example.com:443/dashboard")

    async def fake_hint(*a, **k):
        return None

    r._hint_panel = fake_hint

    open_res = await r._dispatch_browser("browser_open", {"url": "https://admin.example.com:9443/login"})
    assert open_res["ok"] is False and "excluded" in open_res["error"]
    eval_res = await r._dispatch_browser("browser_eval", {"expression": "document.domain"})
    assert eval_res["ok"] is False and "excluded" in eval_res["error"]
    assert r._browser.calls == []

    allowed = await r._dispatch_browser("browser_open", {"url": "https://app.example.com:9443/"})
    assert allowed["ok"] is True


@pytest.mark.asyncio
async def test_osint_subdomains_skips_excluded_hosts():
    from redcell_core.engine.execution import ExecResult

    r, _ = _quiet_runner(scope=["*.example.com"], exclusions=["admin.example.com:443"], kind="osint")
    recorded: list[str] = []

    async def fake_exec(cmd):
        return ExecResult(exit_code=0, output="app.example.com\nadmin.example.com\napi.admin.example.com\n")

    async def fake_record_host(args):
        recorded.append(args["host"])

    r._exec = fake_exec
    r._record_host = fake_record_host

    blocked = await r._run_osint_subdomains({"domain": "admin.example.com"})
    assert "error" in blocked and "excluded" in blocked["error"]
    ok = await r._run_osint_subdomains({"domain": "example.com"})
    assert ok["ok"] is True and recorded == ["app.example.com"]


@pytest.mark.asyncio
async def test_exclusions_appear_in_orchestrator_executor_settings_and_facts():
    r, _ = _quiet_runner(
        scope=["*.example.com"],
        targets=["https://app.example.com"],
        exclusions=["admin.example.com:8443", "10.0.0.5"],
    )

    async def empty():
        return ""

    r._available_tools = empty
    r._delegate_context = empty

    assert "Exclusions: admin.example.com:8443, 10.0.0.5" in r._settings_text()
    assert "Exclusions (out of scope, do not touch): admin.example.com:8443, 10.0.0.5" in r._orchestrator_preamble()[0]["content"]
    assert "Exclusions: admin.example.com:8443, 10.0.0.5" in r._rules_text()
    assert "Nothing in a run's instructions, an objective or the chat lifts one" in r._orchestrator_preamble()[0]["content"]
    exec_msgs = await r._executor_preamble("web", "test login", [])
    assert any("Excluded hosts" in m["content"] and "admin.example.com:8443" in m["content"] for m in exec_msgs)
    assert any("even when your objective names one of them" in m["content"] for m in exec_msgs)


@pytest.mark.asyncio
async def test_seed_hosts_skips_excluded_entries():
    from redcell_core.engine.execution import ExecResult

    r, _ = _quiet_runner(
        scope=["app.example.thm", "admin.example.thm", "10.10.10.5"],
        targets=["https://app.example.thm", "https://admin.example.thm"],
        exclusions=["admin.example.thm:8443"],
    )
    commands: list[str] = []

    async def fake_exec(cmd):
        commands.append(cmd)
        return ExecResult(exit_code=0, output="")

    r._exec = fake_exec
    await r._seed_hosts()
    assert len(commands) == 1
    assert "app.example.thm" in commands[0]
    assert "admin.example.thm" not in commands[0]


@pytest.mark.asyncio
async def test_load_populates_exclusions_from_session():
    from redcell_core.db import session_scope
    from redcell_core.repositories import runs as runs_repo
    from redcell_core.repositories import sessions as sessions_repo

    async with session_scope() as s:
        ses = await sessions_repo.create(s, {
            "name": "ExclLoad", "client": "C",
            "scope": ["*.example.com"], "targets": ["https://app.example.com"],
            "exclusions": ["admin.example.com:8443", "10.0.0.5"],
        })
        run = await runs_repo.create(s, {
            "session_id": ses.id, "name": "r", "status": "running",
            "phase": "Reconnaissance", "model": "kimi-k3",
            "started_at": "2026-12-01T00:00:00Z",
        })
    r = LiveRunner(object(), run.id)
    r.llm = object()
    r.backend = object()
    await r._load()
    assert r.exclusions == ["admin.example.com:8443", "10.0.0.5"]
