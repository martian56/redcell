from __future__ import annotations

import ast
import asyncio
import importlib.machinery
import importlib.util
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from redcell_core.engine import scope
from redcell_core.engine.browser import BrowserManager
from redcell_core.engine.kinds import get_kind
from redcell_core.engine.run import gating
from redcell_core.engine.runner import LiveRunner

REPO_ROOT = Path(__file__).resolve().parents[3]
KALI_DIR = REPO_ROOT / "docker" / "kali"


PROXY_WITH_LOGIN = "http://" + ":".join(("alice", "supersecret")) + "@proxy.local:8080"


def _load_kali_module(name: str, filename: str):
    path = KALI_DIR / filename
    if not path.exists():
        pytest.fail(f"missing Kali browser helper module: {path}")
    if str(KALI_DIR) not in sys.path:
        sys.path.insert(0, str(KALI_DIR))
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Res:
    def __init__(self, output: str = '{"ok": true}') -> None:
        self.output = output


class _FakeBackend:
    def __init__(self, responses=None) -> None:
        self.commands: list[str] = []
        self._responses = list(responses) if responses is not None else None

    async def run(self, cmd: str, **_kw):
        self.commands.append(cmd)
        if self._responses is not None and self._responses:
            nxt = self._responses.pop(0)
            return _Res(nxt(cmd) if callable(nxt) else nxt)
        return _Res('{"ok": true}')


class _FakeCdp:
    def __init__(self, targets: list[dict] | None = None) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.handlers: dict[str, list] = {}
        self.targets = targets if targets is not None else [{"targetId": "MAIN", "type": "page"}]
        self.on_send = None

    def on(self, event: str, fn) -> None:
        self.handlers.setdefault(event, []).append(fn)

    async def send(self, method: str, params: dict | None = None) -> dict:
        payload = dict(params or {})
        self.sent.append((method, payload))
        if self.on_send is not None:
            self.on_send(method, payload)
        if method == "Target.getTargets":
            return {"targetInfos": list(self.targets)}
        return {}

    async def emit(self, event: str, params: dict) -> None:
        for fn in list(self.handlers.get(event, [])):
            res = fn(params)
            if asyncio.iscoroutine(res):
                await res


@pytest.mark.parametrize("url, exclusions, expected", [
    ("https://admin.example.com/login", ["admin.example.com"], True),
    ("https://ADMIN.EXAMPLE.COM.:8443/login", ["admin.example.com"], True),
    ("https://admin.example.com:9443/login", ["http://admin.example.com:8443"], True),
    ("https://sub.admin.example.com/a", ["admin.example.com"], True),
    ("https://api.internal/v1", ["*.internal"], True),
    ("https://internal/v1", ["*.internal"], True),
    ("https://app.example.com/", ["admin.example.com"], False),
    ("http://10.0.0.5:8080/x", ["10.0.0.5"], True),
    ("http://10.5/", ["10.0.0.5"], True),
    ("http://0x0a.0.0.5/", ["10.0.0.5"], True),
    ("http://012.0.0.5/", ["10.0.0.5"], True),
    ("http://167772165/", ["10.0.0.5"], True),
    ("http://[::ffff:10.0.0.5]/", ["10.0.0.5"], True),
    ("http://10.0.0.42/", ["10.0.0.0/24"], True),
    ("http://10.0.1.1/", ["10.0.0.0/24"], False),
    ("http://10.0.0.5/", ["10.0.0.0/255.255.255.0"], True),
    ("http://10.0.0.7/", ["10.0.0.1-10.0.0.9"], True),
    ("http://10.0.0.10/", ["10.0.0.1-10.0.0.9"], False),
    ("http://10.1.128.1/", ["10.0-1.0-128.1"], True),
    ("http://10.0.99.5/", ["10.0.*.1,5"], True),
    ("http://[2001:db8::42]:8080/", ["2001:db8::/32"], True),
    ("http://allowed.example.com@admin.example.com/", ["admin.example.com"], True),
    ("ws://admin.example.com/socket", ["admin.example.com"], True),
    ("wss://sub.admin.example.com/socket", ["admin.example.com"], True),
])
def test_kali_matcher_matches_core_is_excluded(url, exclusions, expected):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    assert scope.is_excluded(url, exclusions) is expected
    assert mod.is_excluded(url, exclusions) is expected
    assert (mod.excluded_request_host(url, exclusions) is not None) is expected


@pytest.mark.parametrize("url", [
    "about:blank",
    "data:text/html,<h1>hi</h1>",
    "blob:https://admin.example.com/1234",
    "chrome://settings",
    "chrome-extension://abc/page.html",
    "file:///tmp/test.html",
])
def test_non_network_browser_urls_are_never_blocked(url):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    assert mod.excluded_request_host(url, ["about", "data", "blob", "chrome", "file", "admin.example.com"]) is None


def test_exclusion_store_reloads_atomic_updates_without_restart(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    excl_file = str(tmp_path / "exclusions.json")
    store = mod.ExclusionStore(excl_file)

    mod.write_exclusions([" admin.example.com ", "", "10.0.0.5"], excl_file)
    assert store.current() == ["admin.example.com", "10.0.0.5"]

    mod.write_exclusions(["other.example.com"], excl_file)
    assert store.current() == ["other.example.com"]

    mod.write_exclusions([], excl_file)
    assert store.current() == []


async def test_exclusion_guard_aborts_redirects_subresources_and_dynamic_updates(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    excl_file = str(tmp_path / "exclusions.json")
    blocked_file = str(tmp_path / "blocked.json")
    ready_file = str(tmp_path / "guard.ready")

    mod.write_exclusions(["admin.example.com:8443"], excl_file)
    cdp = _FakeCdp(targets=[{"targetId": "MAIN", "type": "page"}])
    recorded_before_fail: list[int] = []

    def check_order(method: str, _params: dict):
        if method == "Fetch.failRequest":
            seq, entries = mod.read_blocked_state(blocked_file)
            recorded_before_fail.append(len(entries) if seq else 0)

    cdp.on_send = check_order
    guard = mod.ExclusionGuard(
        cdp,
        exclusions_path=excl_file,
        blocked_path=blocked_file,
        ready_path=ready_file,
    )
    await guard.start()

    assert Path(ready_file).exists()
    assert ("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]}) in cdp.sent

    # Allowed request continues.
    await guard.handle_paused({
        "requestId": "r1",
        "request": {"url": "https://app.example.com/home"},
        "frameId": "MAIN",
        "resourceType": "Document",
    })
    assert ("Fetch.continueRequest", {"requestId": "r1"}) in cdp.sent

    # Server-side redirect to excluded host is aborted before leaving browser.
    await guard.handle_paused({
        "requestId": "r2",
        "redirectedRequestId": "r1",
        "request": {"url": "https://admin.example.com/sso"},
        "frameId": "MAIN",
        "resourceType": "Document",
    })
    assert ("Fetch.failRequest", {"requestId": "r2", "errorReason": "BlockedByClient"}) in cdp.sent
    assert recorded_before_fail[-1] >= 1

    # Excluded subresources (image, script, child iframe) are aborted as non-navigation hits.
    await guard.handle_paused({
        "requestId": "r3",
        "request": {"url": "https://admin.example.com/pixel.png"},
        "frameId": "MAIN",
        "resourceType": "Image",
    })
    await guard.handle_paused({
        "requestId": "r4",
        "request": {"url": "https://admin.example.com/embed"},
        "frameId": "CHILD_IFRAME",
        "resourceType": "Document",
    })
    assert ("Fetch.failRequest", {"requestId": "r3", "errorReason": "BlockedByClient"}) in cdp.sent
    assert ("Fetch.failRequest", {"requestId": "r4", "errorReason": "BlockedByClient"}) in cdp.sent

    seq, entries = mod.read_blocked_state(blocked_file)
    assert seq == 3
    assert [e["is_navigation"] for e in entries] == [True, False, False]
    assert entries[0]["host"] == "admin.example.com"

    # Mid-run exclusion update takes effect immediately without restarting the guard.
    await guard.handle_paused({
        "requestId": "r5",
        "request": {"url": "https://billing.example.com/pay"},
        "frameId": "MAIN",
        "resourceType": "Document",
    })
    assert ("Fetch.continueRequest", {"requestId": "r5"}) in cdp.sent

    mod.write_exclusions(["admin.example.com:8443", "billing.example.com"], excl_file)
    await guard.handle_paused({
        "requestId": "r6",
        "request": {"url": "https://billing.example.com/pay"},
        "frameId": "MAIN",
        "resourceType": "Document",
    })
    assert ("Fetch.failRequest", {"requestId": "r6", "errorReason": "BlockedByClient"}) in cdp.sent

    guard.cleanup()
    assert not Path(ready_file).exists()


async def test_browser_manager_syncs_exclusions_before_start_and_updates_without_restart():
    be = _FakeBackend()
    mgr = BrowserManager(be, "ses-1", exclusions=["admin.example.com"])

    await mgr.open("https://app.example.com/")
    excl_idx = next(i for i, c in enumerate(be.commands) if c.startswith("rc-browser exclusions "))
    start_idx = next(i for i, c in enumerate(be.commands) if c == "rc-browserd start")
    open_idx = next(i for i, c in enumerate(be.commands) if c.startswith("rc-browser open "))
    assert excl_idx < start_idx < open_idx

    # Calling sync_exclusions with unchanged list is a no-op.
    before_count = len(be.commands)
    await mgr.sync_exclusions(["admin.example.com"])
    assert len(be.commands) == before_count

    # Updating exclusions mid-run syncs without restarting rc-browserd.
    await mgr.sync_exclusions(["admin.example.com", "10.0.0.5"])
    assert be.commands.count("rc-browserd start") == 1
    assert be.commands.count("rc-browserd stop") == 0
    assert be.commands[-1].startswith("rc-browser exclusions ")
    assert "10.0.0.5" in be.commands[-1]


async def test_browser_manager_fails_closed_when_image_lacks_exclusions_support():
    be = _FakeBackend(responses=['{"ok": false, "error": "unknown action exclusions"}'])
    mgr = BrowserManager(be, "ses-1", exclusions=["admin.example.com"])
    out = await mgr.open("https://app.example.com/")
    assert out["ok"] is False
    assert "redcell-kali" in out["error"]
    assert not any(c.startswith("rc-browser open ") for c in be.commands)


async def test_dispatch_browser_syncs_mid_run_exclusions_and_reports_request_block(monkeypatch):
    session = SimpleNamespace(exclusions=["admin.example.com"])

    @asynccontextmanager
    async def no_db():
        yield None

    async def get(_s, _sid):
        return session

    async def owner(_sid):
        return "agent"

    monkeypatch.setattr(gating, "session_scope", no_db)
    monkeypatch.setattr(gating.sessions_repo, "get", get)
    monkeypatch.setattr("redcell_core.engine.run.browser_mobile.steer.get_browser_owner", owner)

    be = _FakeBackend(responses=[
        '{"ok": true, "exclusions": ["admin.example.com"]}',
        'ready',
        json.dumps({
            "ok": False,
            "blocked_exclusion": True,
            "excluded_host": "admin.example.com",
            "excluded_url": "https://admin.example.com/sso",
            "error": "request blocked: admin.example.com is excluded (https://admin.example.com/sso); do not touch excluded hosts",
        }),
        '{"ok": true, "exclusions": ["admin.example.com", "billing.example.com"]}',
        '{"ok": true, "url": "https://app.example.com/"}',
    ])
    r = LiveRunner(bus=None, run_id="run-1")
    r.session_id = "ses-1"
    r.kind = "web"
    r._kindspec = get_kind("web")
    r._browser = BrowserManager(be, "ses-1", exclusions=["admin.example.com"])
    events: list[str] = []

    async def event(_source, _kind, text):
        events.append(text)

    async def hint(*_args):
        return None

    r._event = event
    r._hint_panel = hint

    res = await r._dispatch_browser("browser_click", {"selector": "a.sso"})
    assert res["ok"] is False
    assert "admin.example.com" in res["error"]
    assert "excluded" in res["error"]
    assert any("admin.example.com" in e for e in events)
    assert not any("about:blank" in c for c in be.commands)

    # Mid-run DB update is synced automatically on the next browser call without restarting rc-browserd.
    session.exclusions = ["admin.example.com", "billing.example.com"]
    ok_res = await r._dispatch_browser("browser_read", {})
    assert ok_res["ok"] is True
    assert be.commands.count("rc-browserd start") == 1
    assert any("billing.example.com" in c for c in be.commands if c.startswith("rc-browser exclusions "))


async def test_watch_browser_control_pushes_live_exclusion_updates(monkeypatch):
    async def owner(_sid):
        return "agent"

    monkeypatch.setattr("redcell_core.engine.run.browser_mobile.steer.get_browser_owner", owner)

    class _Bus:
        async def subscribe(self, _channel):
            yield json.dumps({"exclusions": ["billing.example.com"]})

    be = _FakeBackend()
    r = LiveRunner(bus=_Bus(), run_id="run-1")
    r.session_id = "ses-1"
    r._browser = BrowserManager(be, "ses-1")
    r._browser._started = True

    async def event(*_args):
        return None

    r._event = event
    await r._watch_browser_control()
    assert r.exclusions == ["billing.example.com"]
    assert any("billing.example.com" in c for c in be.commands if c.startswith("rc-browser exclusions "))


async def test_browser_manager_revives_dead_guard_and_retries():
    be = _FakeBackend(responses=[
        '{"ok": true, "exclusions": ["admin.example.com"]}',
        'ready',
        '{"ok": false, "error": "browser exclusion guard is not running; restart the browser and retry"}',
        'already running',
        '{"ok": true, "url": "https://app.example.com/", "title": "App"}',
    ])
    mgr = BrowserManager(be, "ses-1", exclusions=["admin.example.com"])
    out = await mgr.open("https://app.example.com/")
    assert out["ok"] is True
    assert be.commands.count("rc-browserd start") == 2


async def test_browser_manager_clears_exclusions_mid_run():
    be = _FakeBackend()
    mgr = BrowserManager(be, "ses-1", exclusions=["admin.example.com"])
    await mgr.open("https://app.example.com/")
    await mgr.sync_exclusions([])
    assert be.commands[-1] == "rc-browser exclusions '[]'"


def test_rc_browser_exclusions_action_and_blocked_navigation_handling(tmp_path, monkeypatch, capsys):
    ex_mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    br_mod = _load_kali_module("rc_browser_helper", "rc-browser")
    excl_file = str(tmp_path / "exclusions.json")
    blocked_file = str(tmp_path / "blocked.json")

    monkeypatch.setattr(br_mod, "write_exclusions", lambda items: ex_mod.write_exclusions(items, excl_file))
    monkeypatch.setattr(br_mod, "read_exclusions", lambda: ex_mod.read_exclusions(excl_file))
    monkeypatch.setattr(br_mod, "read_blocked_state", lambda: ex_mod.read_blocked_state(blocked_file))

    br_mod._run("exclusions", ['["admin.example.com", "10.0.0.5"]'])
    res = json.loads(capsys.readouterr().out.strip())
    assert res == {"ok": True, "exclusions": ["admin.example.com", "10.0.0.5"]}
    assert ex_mod.read_exclusions(excl_file) == ["admin.example.com", "10.0.0.5"]

    br_mod._run("exclusions", ["not-json"])
    bad = json.loads(capsys.readouterr().out.strip())
    assert bad["ok"] is False and "invalid exclusions JSON" in bad["error"]

    # Fail closed when exclusions are set and guard is down.
    monkeypatch.setattr(br_mod, "_guard_alive", lambda: False)
    br_mod._run("open", ["https://app.example.com/"])
    down = json.loads(capsys.readouterr().out.strip())
    assert down["ok"] is False and "exclusion guard is not running" in down["error"]

    # Redirect aborted with ERR_BLOCKED_BY_CLIENT returns clear error naming excluded host.
    blocked_log = ex_mod.BlockedLog(blocked_file)

    class _FakePage:
        def __init__(self):
            self.url = "https://app.example.com/"
            self.main_frame = object()
            self.goto_calls: list[str] = []

        def on(self, _ev, _fn):
            pass

        def remove_listener(self, _ev, _fn):
            pass

        def wait_for_timeout(self, _ms):
            pass

        def goto(self, url, **_kw):
            self.goto_calls.append(url)
            if url == "about:blank":
                self.url = "about:blank"
                return None
            blocked_log.record(
                url="https://admin.example.com/sso",
                host="admin.example.com",
                resource_type="Document",
                frame_id="MAIN",
                is_navigation=True,
            )
            self.url = "chrome-error://chromewebdata/"
            raise RuntimeError("Page.goto: net::ERR_BLOCKED_BY_CLIENT at https://admin.example.com/sso")

        def title(self):
            return "App"

    page = _FakePage()
    open_out = br_mod._open(page, "https://app.example.com/redir", ["admin.example.com"])
    assert open_out["ok"] is False
    assert open_out["blocked_exclusion"] is True
    assert open_out["excluded_host"] == "admin.example.com"
    assert "admin.example.com" in open_out["error"]
    assert page.url == "about:blank"

    # Click navigating to excluded host without raising still reports blocked_exclusion.
    def _click_excluded():
        blocked_log.record(
            url="https://admin.example.com/settings",
            host="admin.example.com",
            resource_type="Document",
            frame_id="MAIN",
            is_navigation=True,
        )

    click_out = br_mod._with_navigation(page, _click_excluded)
    assert click_out["ok"] is False
    assert click_out["blocked_exclusion"] is True
    assert click_out["excluded_host"] == "admin.example.com"

    # Click triggering only a blocked subresource keeps ok=True and reports blocked_excluded_hosts.
    def _click_subresource():
        blocked_log.record(
            url="https://admin.example.com/pixel.png",
            host="admin.example.com",
            resource_type="Image",
            frame_id="MAIN",
            is_navigation=False,
        )

    sub_out = br_mod._with_navigation(page, _click_subresource)
    assert sub_out["ok"] is True
    assert sub_out["blocked_excluded_hosts"] == ["admin.example.com"]


async def test_api_start_browser_syncs_exclusions_before_starting(monkeypatch):
    from app.routers import resources

    calls: list[tuple[str, ...]] = []
    long_exclusions = [f"host-{i:02d}.excluded.example.com" for i in range(15)]

    class _Proc:
        def __init__(self, out: bytes, code: int = 0):
            self._out = out
            self.returncode = code

        async def communicate(self):
            return self._out, b""

    async def fake_exec(*args, **_kw):
        calls.append(args)
        if "exclusions" in args:
            payload = json.dumps({"ok": True, "exclusions": long_exclusions}).encode()
            assert len(payload) > 200
            return _Proc(payload + b"\n", 0)
        return _Proc(b"ready\n", 0)

    monkeypatch.setattr(resources.asyncio, "create_subprocess_exec", fake_exec)
    session = SimpleNamespace(id="ses-1234567890ab", server_id=None, exclusions=long_exclusions)
    res = await resources._start_browser(session)
    assert res["ok"] is True
    assert len(calls) == 2
    assert calls[0][:5] == ("docker", "exec", "redcell-exec-ses-12345678", "rc-browser", "exclusions")
    assert calls[1] == ("docker", "exec", "redcell-exec-ses-12345678", "rc-browserd", "start")


SHARED_MATCHER = (
    "_as_ip", "_strict_ip", "_octet_values", "_Range", "_address_range", "_entry_range", "_bracketed_ipv6",
    "target_host", "_canonical_ip", "_loose_ip", "_canonical_ranges", "_interval_intersects_octets",
    "_ranges_intersect", "_range_overlaps", "is_excluded", "_BRACKETED_RE", "_OCTET_PIECE", "_OCTET",
    "_OCTET_RANGE_RE", "_ANY_OCTET", "_MAPPED_FIRST", "_MAPPED_LAST",
)


def _definitions(path: Path) -> dict[str, str]:
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign):
            found[node.targets[0].id] = ast.dump(node)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            if ast.get_docstring(node):
                node.body = node.body[1:]
            found[node.name] = ast.dump(node)
    return found


def test_kali_matcher_is_the_same_code_as_the_core_matcher():
    core = _definitions(Path(scope.__file__))
    kali = _definitions(KALI_DIR / "rc_browser_exclusions.py")
    assert [name for name in SHARED_MATCHER if core[name] != kali[name]] == []


@pytest.mark.parametrize("content", [None, "", "not json", "[]", "{}", '{"exclusions": "a.test"}', '{"exclusions": [1]}'])
async def test_guard_blocks_everything_when_the_list_cannot_be_read(tmp_path, content):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = tmp_path / "exclusions.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(mod.ExclusionsUnreadable):
        mod.read_exclusions(str(path))
    blocked = str(tmp_path / "blocked.json")
    guard = mod.ExclusionGuard(_FakeCdp(), exclusions_path=str(path), blocked_path=blocked,
                               ready_path=str(tmp_path / "ready"))
    assert await guard.handle_paused({"requestId": "r", "request": {"url": "https://app.test/"},
                                      "resourceType": "Document"}) is False
    assert guard.cdp.sent[-1][0] == "Fetch.failRequest"
    entry = mod.read_blocked_state(blocked)[1][-1]
    assert "could not be read" in mod.blocked_error(entry)["error"]


async def test_guard_blocks_an_allowed_name_that_resolves_to_an_excluded_address(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path, blocked = str(tmp_path / "exclusions.json"), str(tmp_path / "blocked.json")
    mod.write_exclusions(["10.0.0.0/24"], path)

    async def resolve(host):
        return {"alias.test": ["192.0.2.1", "10.0.0.5"]}.get(host, ["192.0.2.1"])

    guard = mod.ExclusionGuard(_FakeCdp(), exclusions_path=path, blocked_path=blocked,
                               ready_path=str(tmp_path / "ready"), resolve=resolve)
    assert await guard.handle_paused({"requestId": "a", "request": {"url": "https://app.test/"}}) is True
    assert await guard.handle_paused({"requestId": "b", "request": {"url": "https://alias.test/"}}) is False
    assert mod.read_blocked_state(blocked)[1][-1]["host"] == "alias.test (10.0.0.5)"


class _Writer:
    def __init__(self) -> None:
        self.data = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.data += data

    async def drain(self) -> None:
        return None

    def can_write_eof(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True


def _socks_client(host: str, port: int = 443):
    reader = asyncio.StreamReader()
    name = host.encode()
    reader.feed_data(b"\x05\x01\x00" + b"\x05\x01\x00\x03" + bytes([len(name)]) + name + port.to_bytes(2, "big"))
    return reader, _Writer()


def _proxy(mod, tmp_path, exclusions, addresses):
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions(exclusions, path)
    dialled: list[tuple[str, int]] = []
    upstream = (asyncio.StreamReader(), _Writer())

    async def resolve(host):
        if host not in addresses:
            raise OSError("not found")
        return addresses[host]

    async def connect(address, port):
        dialled.append((address, port))
        return upstream

    proxy = mod.ExclusionProxy(mod.ExclusionStore(path), mod.BlockedLog(str(tmp_path / "blocked.json")),
                               resolve=resolve, connect=connect)
    return proxy, dialled, upstream, path


@pytest.mark.parametrize("host, exclusions, code", [
    ("admin.test", ["admin.test"], 2),
    ("sub.internal", ["*.internal"], 2),
    ("167772165", ["10.0.0.5"], 2),
    ("alias.test", ["10.0.0.0/24"], 2),
    ("missing.test", ["admin.test"], 4),
])
async def test_proxy_never_connects_to_a_refused_host(tmp_path, host, exclusions, code):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, dialled, _, _ = _proxy(mod, tmp_path, exclusions, {"alias.test": ["192.0.2.1", "10.0.0.5"]})
    reader, writer = _socks_client(host)
    await proxy.handle(reader, writer)
    assert writer.data[:4] == b"\x05\x00\x05" + bytes([code])
    assert dialled == [] and writer.closed


async def test_proxy_refuses_everything_when_the_list_cannot_be_read(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, dialled, _, path = _proxy(mod, tmp_path, [], {"app.test": ["192.0.2.1"]})
    Path(path).unlink()
    reader, writer = _socks_client("app.test")
    await proxy.handle(reader, writer)
    assert writer.data[3] == 2 and dialled == []


async def test_proxy_relays_allowed_hosts_and_cuts_them_when_they_become_excluded(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, dialled, upstream, path = _proxy(mod, tmp_path, ["admin.test"], {"app.test": ["192.0.2.1"]})
    reader, writer = _socks_client("app.test")
    reader.feed_data(b"hello")
    upstream[0].feed_data(b"world")
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)
    assert dialled == [("192.0.2.1", 443)]
    assert upstream[1].data == b"hello" and writer.data.endswith(b"world")
    proxy.close_excluded()
    assert not task.done() and proxy.tunnels
    mod.write_exclusions(["admin.test", "192.0.2.0/24"], path)
    proxy.close_excluded()
    await asyncio.wait_for(task, 2)
    assert writer.closed and upstream[1].closed and proxy.tunnels == {}


async def test_browser_starts_with_every_connection_sent_through_the_guard():
    script = (KALI_DIR / "rc-browserd").read_text(encoding="utf-8")
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    assert f"PROXY_PORT={mod.PROXY_PORT}" in script
    assert "--proxy-bypass-list=<-loopback>" in script
    assert "--webrtc-ip-handling-policy=disable_non_proxied_udp" in script


async def test_newly_excluded_pages_are_left(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    netlog = _load_kali_module("rc_browser_netlog", "rc-browser-netlog")
    path = str(tmp_path / "exclusions.json")
    left: list[str] = []

    def page(url):
        async def goto(to, **_kw):
            left.append(f"{url} {to}")
        return SimpleNamespace(frames=[SimpleNamespace(url=url)], goto=goto)

    browser = SimpleNamespace(contexts=[SimpleNamespace(pages=[page("https://a.test/"), page("https://b.test/")])])
    guard = SimpleNamespace(store=mod.ExclusionStore(path))
    proxy = SimpleNamespace(close_excluded=lambda: None)
    mod.write_exclusions([], path)
    applied = await netlog._apply_changes(browser, guard, proxy, None)
    assert left == []
    mod.write_exclusions(["b.test"], path)
    await netlog._apply_changes(browser, guard, proxy, applied)
    assert left == ["https://b.test/ about:blank"]


async def test_browser_manager_explains_an_old_image_that_has_no_running_browser():
    be = _FakeBackend(responses=['{"ok": false, "error": "BrowserType.connect_over_cdp: connect ECONNREFUSED"}'])
    out = await BrowserManager(be, "ses-1", exclusions=["admin.test"]).open("https://app.test/")
    assert out["ok"] is False and "pull the latest redcell-kali image" in out["error"]
    assert len(be.commands) == 1


async def test_browser_manager_still_opens_on_an_old_image_without_exclusions():
    be = _FakeBackend(responses=['{"ok": false, "error": "unknown action exclusions"}', "ready",
                                 '{"ok": true, "url": "https://app.test/"}'])
    assert (await BrowserManager(be, "ses-1").open("https://app.test/"))["ok"] is True


async def test_browser_manager_sets_the_list_again_when_the_helper_cannot_read_it():
    be = _FakeBackend(responses=[
        '{"ok": true}', "ready",
        '{"ok": false, "error": "the exclusion list could not be read, so every browser request is blocked"}',
        '{"ok": true}', '{"ok": true, "url": "https://app.test/"}'])
    out = await BrowserManager(be, "ses-1", exclusions=["admin.test"]).open("https://app.test/")
    assert out["ok"] is True
    assert [c.split()[1] for c in be.commands] == ["exclusions", "start", "open", "exclusions", "open"]


async def test_browser_manager_reports_a_browser_that_did_not_start():
    class _Failing(_FakeBackend):
        async def run(self, cmd: str, **kw):
            res = await super().run(cmd, **kw)
            if cmd == "rc-browserd start":
                return SimpleNamespace(exit_code=1, output="browser request guard failed to start")
            return res

    be = _Failing()
    out = await BrowserManager(be, "ses-1").open("https://app.test/")
    assert out["ok"] is False and "guard failed to start" in out["error"]
    assert not any(c.startswith("rc-browser open") for c in be.commands)


def test_upstream_proxy_from_env_parses_schemes_creds_and_no_proxy():
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    assert mod.upstream_proxy_from_env({}) is None
    http_p = mod.upstream_proxy_from_env({
        "HTTP_PROXY": "http://op%40team:p%3Ass@proxy.local:8080",
        "NO_PROXY": "localhost, .internal.test, 10.0.0.0/8",
    })
    assert http_p is not None
    assert (http_p.scheme, http_p.host, http_p.port) == ("http", "proxy.local", 8080)
    assert (http_p.username, http_p.password) == ("op@team", "p:ss")
    assert http_p.bypasses("localhost") is True
    assert http_p.bypasses("api.internal.test") is True
    assert http_p.bypasses("internal.test") is True
    assert http_p.bypasses("10.2.3.4") is True
    assert http_p.bypasses("192.0.2.1") is False
    assert http_p.bypasses("app.test") is False

    # Lowercase all_proxy takes precedence over uppercase HTTP_PROXY.
    socks_p = mod.upstream_proxy_from_env({
        "HTTP_PROXY": "http://ignored:8080",
        "all_proxy": "socks5h://socks.local",
        "no_proxy": "*",
    })
    assert socks_p is not None
    assert (socks_p.scheme, socks_p.host, socks_p.port) == ("socks5h", "socks.local", 1080)
    assert socks_p.bypasses("anything.test") is True

    https_p = mod.upstream_proxy_from_env({"https_proxy": "https://tls-proxy.local"})
    assert https_p is not None
    assert (https_p.scheme, https_p.host, https_p.port) == ("https", "tls-proxy.local", 443)

    bare_p = mod.upstream_proxy_from_env({"http_proxy": "proxy.local:3128"})
    assert bare_p is not None
    assert (bare_p.scheme, bare_p.host, bare_p.port) == ("http", "proxy.local", 3128)

    with pytest.raises(ValueError, match="unsupported upstream proxy scheme"):
        mod.upstream_proxy_from_env({"http_proxy": "ftp://proxy.local:21"})


@pytest.mark.parametrize("host, exclusions, code", [
    ("admin.test", ["admin.test"], 2),
    ("sub.internal", ["*.internal"], 2),
    ("167772165", ["10.0.0.5"], 2),
    ("alias.test", ["10.0.0.0/24"], 2),
])
async def test_proxy_with_upstream_refuses_excluded_host_and_resolved_ip_before_dialling(tmp_path, host, exclusions, code):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions(exclusions, path)
    dialled: list[tuple[str, int, dict]] = []

    async def resolve(name):
        return {"alias.test": ["192.0.2.1", "10.0.0.5"]}.get(name, ["192.0.2.1"])

    async def connect(address, port, **kw):
        dialled.append((address, port, kw))
        return asyncio.StreamReader(), _Writer()

    upstream = mod.UpstreamProxy(scheme="http", host="egress.local", port=8080)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        resolve=resolve,
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client(host)
    await proxy.handle(reader, writer)
    assert writer.data[:4] == b"\x05\x00\x05" + bytes([code])
    assert dialled == [] and writer.closed
    assert mod.read_blocked_state(blocked_path)[1][-1]["resource_type"] == "Connection"


async def test_proxy_with_upstream_refuses_everything_when_list_unreadable(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions([], path)
    Path(path).unlink()
    dialled: list[tuple[str, int]] = []

    async def connect(address, port, **_kw):
        dialled.append((address, port))
        return asyncio.StreamReader(), _Writer()

    upstream = mod.UpstreamProxy(scheme="socks5", host="egress.local", port=1080)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=lambda _h: asyncio.sleep(0, result=["192.0.2.1"]),
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client("app.test")
    await proxy.handle(reader, writer)
    assert writer.data[3] == 2 and dialled == []


@pytest.mark.parametrize("scheme, username, password, expect_ssl", [
    ("http", None, None, False),
    ("http", "alice", "s3cr3t", False),
    ("https", "bob", "pw", True),
])
async def test_proxy_chains_http_and_https_connect_upstream(tmp_path, scheme, username, password, expect_ssl):
    import base64

    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions(["admin.test"], path)
    dialled: list[tuple[str, int, dict]] = []
    up_reader = asyncio.StreamReader()
    up_writer = _Writer()
    up_reader.feed_data(b"HTTP/1.1 200 Connection Established\r\n\r\nworld")

    async def resolve(_host):
        return ["192.0.2.10"]

    async def connect(address, port, **kw):
        dialled.append((address, port, kw))
        return up_reader, up_writer

    upstream = mod.UpstreamProxy(scheme=scheme, host="egress.local", port=8443, username=username, password=password)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=resolve,
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client("app.test", 443)
    reader.feed_data(b"hello")
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)

    assert dialled == [("egress.local", 8443, {"ssl": True} if expect_ssl else {})]
    assert up_writer.data.startswith(b"CONNECT app.test:443 HTTP/1.1\r\nHost: app.test:443\r\n")
    if username is not None:
        token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        assert f"Proxy-Authorization: Basic {token}\r\n".encode() in up_writer.data
    else:
        assert b"Proxy-Authorization:" not in up_writer.data
    assert up_writer.data.endswith(b"\r\n\r\nhello")
    assert writer.data[:4] == b"\x05\x00\x05\x00"
    assert writer.data.endswith(b"world")

    mod.write_exclusions(["admin.test", "192.0.2.0/24"], path)
    proxy.close_excluded()
    await asyncio.wait_for(task, 2)
    assert writer.closed and up_writer.closed and proxy.tunnels == {}


async def test_proxy_http_connect_failure_returns_socks_error_and_closes_upstream(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions([], path)
    up_reader = asyncio.StreamReader()
    up_writer = _Writer()
    up_reader.feed_data(b"HTTP/1.1 407 Proxy Auth Required\r\n\r\n")

    async def connect(_address, _port, **_kw):
        return up_reader, up_writer

    upstream = mod.UpstreamProxy(scheme="http", host="egress.local", port=8080)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=lambda _h: asyncio.sleep(0, result=["192.0.2.10"]),
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client("app.test", 443)
    await proxy.handle(reader, writer)
    assert writer.data[:4] == b"\x05\x00\x05\x05"
    assert up_writer.closed and writer.closed


@pytest.mark.parametrize("username, password, reply_method, auth_reply", [
    (None, None, b"\x05\x00", b""),
    ("u", "p", b"\x05\x02", b"\x01\x00"),
])
async def test_proxy_chains_socks5_upstream_with_and_without_auth(tmp_path, username, password, reply_method, auth_reply):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions([], path)
    up_reader = asyncio.StreamReader()
    up_writer = _Writer()
    up_reader.feed_data(reply_method + auth_reply + b"\x05\x00\x00\x01\x7f\x00\x00\x01\x04\x38world")
    dialled: list[tuple[str, int]] = []

    async def connect(address, port, **_kw):
        dialled.append((address, port))
        return up_reader, up_writer

    upstream = mod.UpstreamProxy(scheme="socks5", host="socks.local", port=1080, username=username, password=password)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=lambda _h: asyncio.sleep(0, result=["192.0.2.20"]),
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client("app.test", 443)
    reader.feed_data(b"hello")
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)

    assert dialled == [("socks.local", 1080)]
    if username is None:
        assert up_writer.data.startswith(b"\x05\x01\x00\x05\x01\x00\x03\x08app.test\x01\xbb")
    else:
        assert up_writer.data.startswith(b"\x05\x02\x00\x02\x01\x01u\x01p\x05\x01\x00\x03\x08app.test\x01\xbb")
    assert up_writer.data.endswith(b"hello")
    assert writer.data[:4] == b"\x05\x00\x05\x00"
    assert writer.data.endswith(b"world")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_proxy_socks5_auth_failure_closes_upstream(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions([], path)
    up_reader = asyncio.StreamReader()
    up_writer = _Writer()
    up_reader.feed_data(b"\x05\x02\x01\x01")

    async def connect(_address, _port, **_kw):
        return up_reader, up_writer

    upstream = mod.UpstreamProxy(scheme="socks5", host="socks.local", port=1080, username="u", password="bad")
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=lambda _h: asyncio.sleep(0, result=["192.0.2.20"]),
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client("app.test", 443)
    await proxy.handle(reader, writer)
    assert writer.data[:4] == b"\x05\x00\x05\x05"
    assert up_writer.closed and writer.closed


async def test_proxy_bypasses_upstream_for_no_proxy_and_forwards_unresolvable_internal_host(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions(["admin.internal"], path)
    dialled: list[tuple[str, int]] = []
    sent: list[_Writer] = []

    async def resolve(host):
        if host == "local.direct":
            return ["127.0.0.1"]
        raise OSError("not in local dns")

    async def connect(address, port, **_kw):
        dialled.append((address, port))
        r = asyncio.StreamReader()
        w = _Writer()
        sent.append(w)
        if address == "egress.local":
            r.feed_data(b"HTTP/1.1 200 OK\r\n\r\n")
        return r, w

    upstream = mod.UpstreamProxy(scheme="http", host="egress.local", port=8080, no_proxy=("local.direct",))
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=resolve,
        connect=connect,
        upstream=upstream,
    )

    # Bypassed host connects directly, not through egress.local.
    r1, w1 = _socks_client("local.direct", 8000)
    t1 = asyncio.create_task(proxy.handle(r1, w1))
    for _ in range(30):
        await asyncio.sleep(0)
    assert dialled == [("127.0.0.1", 8000)]
    t1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t1

    # Internal-only host that fails local DNS is forwarded by hostname through the upstream proxy.
    r2, w2 = _socks_client("internal.corp", 443)
    t2 = asyncio.create_task(proxy.handle(r2, w2))
    for _ in range(30):
        await asyncio.sleep(0)
    assert dialled[-1] == ("egress.local", 8080)
    assert sent[-1].data.startswith(b"CONNECT internal.corp:443 HTTP/1.1\r\n")

    # Updating exclusions to exclude internal.corp cuts the active tunnel even without a recorded IP.
    mod.write_exclusions(["admin.internal", "internal.corp"], path)
    proxy.close_excluded()
    await asyncio.wait_for(t2, 2)
    assert w2.closed and sent[-1].closed and proxy.tunnels == {}


async def test_proxy_with_upstream_refuses_unresolvable_host_when_address_exclusions_apply(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions(["10.0.0.0/24"], path)
    dialled: list[tuple[str, int]] = []

    async def resolve(_host):
        raise OSError("not in local dns")

    async def connect(address, port, **_kw):
        dialled.append((address, port))
        return asyncio.StreamReader(), _Writer()

    upstream = mod.UpstreamProxy(scheme="http", host="egress.local", port=8080)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        resolve=resolve,
        connect=connect,
        upstream=upstream,
    )
    reader, writer = _socks_client("internal.corp", 443)
    await proxy.handle(reader, writer)
    assert writer.data[:4] == b"\x05\x00\x05\x02"
    assert dialled == [] and writer.closed
    assert mod.read_blocked_state(blocked_path)[1][-1]["host"] == "internal.corp"


async def test_proxy_http_connect_rejects_crlf_in_target_host(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions([], path)
    up_writer = _Writer()
    upstream = mod.UpstreamProxy(scheme="http", host="egress.local", port=8080)
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        upstream=upstream,
    )
    with pytest.raises(OSError, match="invalid target host"):
        await proxy._handshake_http_connect(
            asyncio.StreamReader(),
            up_writer,
            upstream,
            "evil.test\r\nX-Injected: 1",
            443,
        )
    assert up_writer.data == b""


async def test_browserd_always_routes_chromium_through_guard_and_netlog_chains_upstream():
    browserd = (KALI_DIR / "rc-browserd").read_text(encoding="utf-8")
    netlog = (KALI_DIR / "rc-browser-netlog").read_text(encoding="utf-8")
    assert '"--proxy-server=socks5://127.0.0.1:${PROXY_PORT}"' in browserd
    assert "env -u http_proxy -u https_proxy -u all_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY" in browserd
    assert 'if [ -z "${http_proxy}' not in browserd
    assert "curl --noproxy '*'" in browserd
    assert "upstream=upstream_proxy_from_env()" in netlog
    assert "resolve=resolve_host" in netlog


async def test_api_browser_start_passes_session_proxy_env_and_scrubs_creds(monkeypatch):
    from app.routers import resources

    calls: list[tuple[str, ...]] = []

    class _Proc:
        def __init__(self, out: bytes, code: int = 0):
            self._out = out
            self.returncode = code

        async def communicate(self):
            return self._out, b""

    async def fake_exec(*args, **_kw):
        calls.append(args)
        if "exclusions" in args:
            return _Proc(json.dumps({"ok": True, "exclusions": ["admin.test"]}).encode() + b"\n", 0)
        return _Proc(f"failed via {PROXY_WITH_LOGIN}\n".encode(), 1)

    fake_session = SimpleNamespace(
        id="ses-999999999999",
        server_id=None,
        exclusions=["admin.test"],
        proxy_id="prx-1",
    )
    fake_proxy = SimpleNamespace(url="proxy.local:8080", kind="http", username="alice")

    async def fake_get_session(_s, _sid):
        return fake_session

    async def fake_get_proxy(_s, _pid):
        return fake_proxy

    async def fake_get_secret(_s, _pid):
        return "supersecret"

    async def fake_owner(_sid):
        return "agent"

    monkeypatch.setattr(resources.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(resources, "_get_session", fake_get_session)
    monkeypatch.setattr(resources.proxies_repo, "get", fake_get_proxy)
    monkeypatch.setattr(resources.proxies_repo, "get_secret", fake_get_secret)
    monkeypatch.setattr(resources.steer, "get_browser_owner", fake_owner)

    res = await resources.browser_start("ses-999999999999", s=SimpleNamespace())
    assert res["ok"] is False
    assert "supersecret" not in str(res["detail"])
    assert "proxy.local:8080" in str(res["detail"])
    assert len(calls) == 2
    assert calls[0][:5] == ("docker", "exec", "redcell-exec-ses-99999999", "rc-browser", "exclusions")
    assert f"http_proxy={PROXY_WITH_LOGIN}" in calls[1]
    assert f"https_proxy={PROXY_WITH_LOGIN}" in calls[1]
    assert f"all_proxy={PROXY_WITH_LOGIN}" in calls[1]
    assert "NO_PROXY=localhost,127.0.0.1,::1" in calls[1]
    assert calls[1][-3:] == ("redcell-exec-ses-99999999", "rc-browserd", "start")


def _upstream_proxy(mod, tmp_path, exclusions, answers, reply=b"HTTP/1.1 200 OK\r\n\r\n", **upstream):
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions(exclusions, path)
    seen = SimpleNamespace(path=path, resolved=[], dialled=[], writers=[])

    async def resolve(host):
        seen.resolved.append(host)
        if host not in answers:
            raise OSError("not in local dns")
        return answers[host]

    async def connect(address, port, **_kw):
        seen.dialled.append((address, port))
        reader = asyncio.StreamReader()
        reader.feed_data(reply)
        seen.writers.append(_Writer())
        return reader, seen.writers[-1]

    settings = {"scheme": "http", "host": "egress.local", "port": 8080, "no_proxy": ("localhost", "127.0.0.1", "::1")}
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=resolve,
        connect=connect,
        upstream=mod.UpstreamProxy(**{**settings, **upstream}),
    )
    return proxy, seen


async def _open_tunnel(proxy, host, port=443):
    reader, writer = _socks_client(host, port)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)
    return task, writer


async def _drop_tunnel(task):
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("exclusions", [[], ["10.0.0.0/24"]])
async def test_target_that_also_resolves_to_loopback_is_never_dialled_directly(tmp_path, exclusions):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, exclusions, {"app.test": ["192.0.2.1", "127.0.0.1"]})
    task, writer = await _open_tunnel(proxy, "app.test")
    assert writer.data[3] == 0
    assert seen.dialled == [("egress.local", 8080)]
    await _drop_tunnel(task)


@pytest.mark.parametrize("added, closed", [
    ("10.0.0.5", True),
    ("10.0.0.0/8", True),
    ("10.0.0.1-10.0.0.9", True),
    ("other.test", False),
])
async def test_tunnel_opened_by_name_closes_when_an_address_is_excluded_later(tmp_path, added, closed):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["admin.test"], {})
    task, writer = await _open_tunnel(proxy, "internal.corp")
    assert writer.data[3] == 0 and len(proxy.tunnels) == 1
    mod.write_exclusions(["admin.test", added], seen.path)
    proxy.close_excluded()
    if closed:
        await asyncio.wait_for(task, 2)
        assert writer.closed and seen.writers[0].closed and proxy.tunnels == {}
    else:
        for _ in range(20):
            await asyncio.sleep(0)
        assert not task.done() and len(proxy.tunnels) == 1
        await _drop_tunnel(task)


async def test_upstream_gets_the_name_and_nothing_is_resolved_without_address_exclusions(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["admin.test", "*.internal"], {"app.test": ["192.0.2.1"]})
    task, _ = await _open_tunnel(proxy, "app.test")
    assert seen.resolved == []
    assert seen.writers[0].data.startswith(b"CONNECT app.test:443 HTTP/1.1\r\n")
    await _drop_tunnel(task)


async def test_upstream_gets_the_checked_address_when_address_exclusions_apply(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["10.0.0.0/24"], {"app.test": ["192.0.2.1"]})
    task, _ = await _open_tunnel(proxy, "app.test")
    assert seen.resolved == ["app.test"]
    assert seen.writers[0].data.startswith(b"CONNECT 192.0.2.1:443 HTTP/1.1\r\n")
    assert list(proxy.tunnels.values()) == [("app.test", "192.0.2.1")]
    await _drop_tunnel(task)


async def test_no_proxy_host_is_resolved_and_dialled_directly(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, [], {"localhost": ["127.0.0.1"]})
    task, _ = await _open_tunnel(proxy, "localhost", 8000)
    assert seen.dialled == [("127.0.0.1", 8000)]
    await _drop_tunnel(task)


@pytest.mark.parametrize("scheme, reply, reason", [
    ("http", b"HTTP/1.1 407 Proxy Auth Required\r\n\r\n", "status 407"),
    ("http", b"HTTP/1.1 403 Forbidden\r\n\r\n", "status 403"),
    ("socks5", b"\x05\x02\x01\x01", "rejected credentials"),
])
async def test_upstream_failure_is_printed_without_credentials(tmp_path, capsys, scheme, reply, reason):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, _ = _upstream_proxy(mod, tmp_path, [], {}, reply, scheme=scheme, username="alice", password="s3cr3t")
    task, writer = await _open_tunnel(proxy, "app.test")
    await asyncio.wait_for(task, 2)
    err = capsys.readouterr().err
    assert writer.data[3] == 5
    assert reason in err and "app.test:443" in err and "egress.local:8080" in err
    assert "alice" not in err and "s3cr3t" not in err


@pytest.mark.parametrize("scheme", ["http", "socks5"])
@pytest.mark.parametrize("host", ["evil.test\r\nX-Injected: 1", "admin.test\x00.evil.test", "user@admin.test", ""])
async def test_malformed_socks_host_is_dropped_before_the_upstream_is_contacted(tmp_path, scheme, host):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["admin.test"], {}, scheme=scheme)
    reader, writer = _socks_client(host)
    await asyncio.wait_for(proxy.handle(reader, writer), 2)
    assert writer.data == b"\x05\x00" and writer.closed
    assert seen.dialled == [] and seen.resolved == []


async def test_api_browser_start_refuses_when_the_session_proxy_is_gone(monkeypatch):
    from app.routers import resources

    calls: list[tuple[str, ...]] = []

    async def fake_exec(*args, **_kw):
        calls.append(args)
        raise AssertionError("docker must not run")

    async def fake_get_session(_s, _sid):
        return SimpleNamespace(id="ses-999999999999", server_id=None, exclusions=[], proxy_id="prx-gone")

    async def no_proxy(_s, _pid):
        return None

    async def fake_owner(_sid):
        return "agent"

    monkeypatch.setattr(resources.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(resources, "_get_session", fake_get_session)
    monkeypatch.setattr(resources.proxies_repo, "get", no_proxy)
    monkeypatch.setattr(resources.steer, "get_browser_owner", fake_owner)

    res = await resources.browser_start("ses-999999999999", s=SimpleNamespace())
    assert res["ok"] is False and res["owner"] == "agent"
    assert "proxy picked for this session no longer exists" in str(res["detail"])
    assert calls == []


@pytest.mark.parametrize("scheme, partial, added", [
    ("http", b"", "app.test"),
    ("socks5", b"", "app.test"),
    ("socks5", b"\x05\x02", "10.0.0.0/8"),
])
async def test_pending_upstream_attempt_is_dropped_when_it_becomes_excluded(tmp_path, scheme, partial, added):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, [], {}, partial, scheme=scheme, username="u", password="p")
    task, writer = await _open_tunnel(proxy, "app.test")
    assert len(seen.writers) == 1 and writer.data == b"\x05\x00"
    mod.write_exclusions([added], seen.path)
    proxy.close_excluded()
    await asyncio.wait_for(task, 2)
    assert writer.data[2:4] == b"\x05\x02" and writer.closed
    assert seen.writers[0].closed and proxy.tunnels == {}


@pytest.mark.parametrize("through_proxy", [True, False])
async def test_next_address_is_not_tried_after_the_host_becomes_excluded(tmp_path, through_proxy):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["10.0.0.0/24"], {"app.test": ["192.0.2.1", "192.0.2.2"]})
    if not through_proxy:
        proxy.upstream = None
    dialled: list[str] = []

    async def connect(address, _port, **_kw):
        dialled.append(address)
        mod.write_exclusions(["app.test"], seen.path)
        raise OSError("connection refused")

    proxy.connect = connect
    reader, writer = _socks_client("app.test")
    await asyncio.wait_for(proxy.handle(reader, writer), 2)
    assert len(dialled) == 1 and writer.data[3] == 2


async def test_plain_http_loads_behind_upstream_that_refuses_connect_to_port_80(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions(["admin.test"], path)
    seen_requests: list[bytes] = []

    async def fake_upstream(up_reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter):
        try:
            head = await up_reader.readuntil(b"\r\n\r\n")
            seen_requests.append(head)
            if head.startswith(b"CONNECT "):
                up_writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            elif head.startswith(b"GET http://app.test/page HTTP/1.1\r\n"):
                up_writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello")
            else:
                up_writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await up_writer.drain()
        finally:
            up_writer.close()

    up_server = await asyncio.start_server(fake_upstream, "127.0.0.1", 0)
    up_port = up_server.sockets[0].getsockname()[1]
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        resolve=lambda _h: asyncio.sleep(0, result=["192.0.2.10"]),
        upstream=mod.UpstreamProxy(scheme="http", host="127.0.0.1", port=up_port),
    )
    proxy_server = await proxy.start("127.0.0.1", 0)
    proxy_port = proxy_server.sockets[0].getsockname()[1]
    try:
        # Allowed plain HTTP target loads through absolute form without CONNECT.
        r1, w1 = await asyncio.open_connection("127.0.0.1", proxy_port)
        w1.write(b"\x05\x01\x00")
        await w1.drain()
        assert await r1.readexactly(2) == b"\x05\x00"
        host = b"app.test"
        w1.write(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (80).to_bytes(2, "big"))
        await w1.drain()
        assert (await r1.readexactly(10))[:4] == b"\x05\x00\x00\x01"
        w1.write(b"GET /page HTTP/1.1\r\nHost: app.test\r\nConnection: keep-alive\r\n\r\n")
        await w1.drain()
        response = await asyncio.wait_for(r1.read(), 2)
        w1.close()
        assert response.startswith(b"HTTP/1.1 200 OK\r\n") and response.endswith(b"\r\n\r\nhello")
        assert len(seen_requests) == 1
        assert not any(r.startswith(b"CONNECT ") for r in seen_requests)
        assert seen_requests[0].startswith(b"GET http://app.test/page HTTP/1.1\r\n")
        assert b"Host: app.test\r\n" in seen_requests[0]
        assert b"Connection: close\r\n" in seen_requests[0]
        assert b"keep-alive" not in seen_requests[0].lower()

        # Excluded host is refused before anything is sent to the upstream proxy.
        r2, w2 = await asyncio.open_connection("127.0.0.1", proxy_port)
        w2.write(b"\x05\x01\x00")
        await w2.drain()
        assert await r2.readexactly(2) == b"\x05\x00"
        bad = b"admin.test"
        w2.write(b"\x05\x01\x00\x03" + bytes([len(bad)]) + bad + (80).to_bytes(2, "big"))
        await w2.drain()
        assert (await r2.readexactly(10))[:4] == b"\x05\x02\x00\x01"
        w2.close()
        assert len(seen_requests) == 1
        assert mod.read_blocked_state(blocked_path)[1][-1]["host"] == "admin.test"
    finally:
        proxy_server.close()
        up_server.close()
        await proxy_server.wait_closed()
        await up_server.wait_closed()


@pytest.mark.parametrize("scheme, expect_ssl", [("http", False), ("https", True)])
async def test_plain_http_rewrites_auth_headers_and_forwards_post_body(tmp_path, scheme, expect_ssl):
    import base64

    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions(["admin.test"], path)
    dialled: list[tuple[str, int, dict]] = []
    up_reader = asyncio.StreamReader()
    up_writer = _Writer()
    up_reader.feed_data(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    up_reader.feed_eof()

    async def connect(address, port, **kw):
        dialled.append((address, port, kw))
        return up_reader, up_writer

    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        resolve=lambda _h: (_ for _ in ()).throw(AssertionError("unexpected DNS lookup")),
        connect=connect,
        upstream=mod.UpstreamProxy(scheme=scheme, host="egress.local", port=8443, username="alice", password="pw"),
    )
    reader, writer = _socks_client("app.test", 80)
    reader.feed_data(
        b"POST /login HTTP/1.1\r\n"
        b"Host: app.test\r\n"
        b"Proxy-Authorization: Basic ZmFrZQ==\r\n"
        b"Proxy-Connection: keep-alive\r\n"
        b"Keep-Alive: timeout=5\r\n"
        b"Connection: keep-alive\r\n"
        b"Content-Length: 7\r\n\r\na=1&b=2"
    )
    reader.feed_eof()
    await asyncio.wait_for(proxy.handle(reader, writer), 2)
    assert dialled == [("egress.local", 8443, {"ssl": True} if expect_ssl else {})]
    token = base64.b64encode(b"alice:pw").decode("ascii")
    assert up_writer.data.startswith(b"POST http://app.test/login HTTP/1.1\r\n")
    assert f"Proxy-Authorization: Basic {token}\r\n".encode() in up_writer.data
    assert b"ZmFrZQ==" not in up_writer.data
    assert b"Proxy-Connection:" not in up_writer.data
    assert b"Keep-Alive:" not in up_writer.data
    assert b"Connection: close\r\n" in up_writer.data
    assert up_writer.data.endswith(b"\r\n\r\na=1&b=2")
    assert writer.data[:4] == b"\x05\x00\x05\x00" and writer.data.endswith(b"\r\n\r\nok")


async def test_plain_http_uses_non_default_port_ipv6_brackets_and_pins_connect(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        ["admin.test"],
        {"app.test": ["192.0.2.1"], "2001:db8::1": ["2001:db8::1"]},
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok",
    )

    r1, w1 = _socks_client("app.test", 8080)
    r1.feed_data(b"GET /api HTTP/1.1\r\nHost: app.test:8080\r\n\r\n")
    t1 = asyncio.create_task(proxy.handle(r1, w1))
    for _ in range(50):
        await asyncio.sleep(0)
    assert seen.resolved == []
    assert seen.writers[0].data.startswith(b"GET http://app.test:8080/api HTTP/1.1\r\n")
    assert b"Host: app.test:8080\r\n" in seen.writers[0].data
    await _drop_tunnel(t1)

    r2, w2 = _socks_client("2001:db8::1", 80)
    r2.feed_data(b"GET /v6 HTTP/1.0\r\n\r\n")
    t2 = asyncio.create_task(proxy.handle(r2, w2))
    for _ in range(50):
        await asyncio.sleep(0)
    assert seen.writers[1].data.startswith(b"GET http://[2001:db8::1]/v6 HTTP/1.0\r\n")
    assert b"Host: [2001:db8::1]\r\n" in seen.writers[1].data
    await _drop_tunnel(t2)

    # When address exclusions pin an IP, keep CONNECT so proxies do not rewrite Host to the IP.
    mod.write_exclusions(["10.0.0.0/24"], seen.path)
    r3, w3 = _socks_client("app.test", 8080)
    r3.feed_data(b"GET /api HTTP/1.1\r\nHost: app.test:8080\r\n\r\n")
    t3 = asyncio.create_task(proxy.handle(r3, w3))
    for _ in range(50):
        await asyncio.sleep(0)
    assert seen.resolved == ["2001:db8::1", "app.test"]
    assert seen.writers[2].data.startswith(b"CONNECT 192.0.2.1:8080 HTTP/1.1\r\n")
    await _drop_tunnel(t3)


async def test_plain_http_accepts_matching_absolute_uri_and_handles_split_method(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        ["admin.test"],
        {"app.test": ["192.0.2.5"]},
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok",
    )
    r1, w1 = _socks_client("app.test", 80)
    r1.feed_data(b"G")
    t1 = asyncio.create_task(proxy.handle(r1, w1))
    for _ in range(20):
        await asyncio.sleep(0)
    r1.feed_data(b"ET http://app.test:80/item?x=1 HTTP/1.1\r\nHost: app.test\r\n\r\n")
    for _ in range(50):
        await asyncio.sleep(0)
    assert seen.resolved == []
    assert seen.writers[0].data.startswith(b"GET http://app.test/item?x=1 HTTP/1.1\r\n")
    assert b"Host: app.test\r\n" in seen.writers[0].data
    await _drop_tunnel(t1)


@pytest.mark.parametrize("port, payload", [
    (8443, b"\x16\x03\x01\x00\x05hello"),
    (80, b"GET /page HTTP/1.1\r\nHost: app.test\r\n\r\n"),
])
async def test_multi_ip_host_with_address_exclusion_uses_connect_on_non_443_ports(tmp_path, port, payload):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        ["10.0.0.0/24"],
        {"app.test": ["192.0.2.1", "192.0.2.2"]},
        b"HTTP/1.1 200 Connection Established\r\n\r\nworld",
    )
    reader, writer = _socks_client("app.test", port)
    reader.feed_data(payload)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)
    expected_connect = f"CONNECT 192.0.2.1:{port} HTTP/1.1\r\n".encode()
    assert seen.resolved == ["app.test"]
    assert seen.writers[0].data.startswith(expected_connect)
    assert seen.writers[0].data.endswith(b"\r\n\r\n" + payload)
    assert writer.data[:4] == b"\x05\x00\x05\x00" and writer.data.endswith(b"world")
    await _drop_tunnel(task)


async def test_address_exclusion_added_during_opening_read_switches_to_connect(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        [],
        {"app.test": ["192.0.2.1", "192.0.2.2"]},
        b"HTTP/1.1 200 Connection Established\r\n\r\n",
    )
    reader, writer = _socks_client("app.test", 80)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(20):
        await asyncio.sleep(0)
    mod.write_exclusions(["10.0.0.0/24"], seen.path)
    reader.feed_data(b"GET /page HTTP/1.1\r\nHost: app.test\r\n\r\n")
    for _ in range(50):
        await asyncio.sleep(0)
    assert seen.resolved == ["app.test"]
    assert seen.writers[0].data.startswith(b"CONNECT 192.0.2.1:80 HTTP/1.1\r\n")
    await _drop_tunnel(task)


async def test_pipelined_requests_are_framed_checked_and_rewritten_individually(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions(["admin.test"], path)
    seen_requests: list[bytes] = []

    async def fake_upstream(up_reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter):
        try:
            head = await up_reader.readuntil(b"\r\n\r\n")
            body = b""
            lower = head.lower()
            if b"transfer-encoding: chunked" in lower:
                chunks = bytearray()
                while True:
                    line = await up_reader.readuntil(b"\r\n")
                    chunks.extend(line)
                    size = int(line[:-2].split(b";", 1)[0], 16)
                    if size == 0:
                        while True:
                            trailer = await up_reader.readuntil(b"\r\n")
                            chunks.extend(trailer)
                            if trailer == b"\r\n":
                                break
                        break
                    chunks.extend(await up_reader.readexactly(size + 2))
                body = bytes(chunks)
            elif b"content-length: " in lower:
                for hdr in head.split(b"\r\n")[1:]:
                    if hdr.lower().startswith(b"content-length:"):
                        body = await up_reader.readexactly(int(hdr.split(b":", 1)[1].strip()))
            seen_requests.append(head + body)
            target = head.split(b" ", 2)[1]
            up_writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                + str(len(target)).encode("ascii")
                + b"\r\n\r\n"
                + target
            )
            await up_writer.drain()
        finally:
            up_writer.close()

    up_server = await asyncio.start_server(fake_upstream, "127.0.0.1", 0)
    up_port = up_server.sockets[0].getsockname()[1]
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        upstream=mod.UpstreamProxy(scheme="http", host="127.0.0.1", port=up_port),
    )
    proxy_server = await proxy.start("127.0.0.1", 0)
    proxy_port = proxy_server.sockets[0].getsockname()[1]

    async def send_pipelined(payload: bytes) -> bytes:
        r, w = await asyncio.open_connection("127.0.0.1", proxy_port)
        w.write(b"\x05\x01\x00")
        await w.drain()
        assert await r.readexactly(2) == b"\x05\x00"
        host = b"app.test"
        w.write(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (80).to_bytes(2, "big"))
        await w.drain()
        assert (await r.readexactly(10))[:4] == b"\x05\x00\x00\x01"
        w.write(payload)
        await w.drain()
        resp = await asyncio.wait_for(r.read(), 2)
        w.close()
        return resp

    try:
        # Excluded pipelined GET never reaches the upstream proxy.
        seen_requests.clear()
        resp1 = await send_pipelined(
            b"GET /one HTTP/1.1\r\nHost: app.test\r\n\r\n"
            b"GET http://admin.test/secret HTTP/1.1\r\nHost: admin.test\r\n\r\n"
        )
        assert b"http://app.test/one" in resp1
        assert len(seen_requests) == 1
        assert b"admin.test" not in b"".join(seen_requests)
        assert mod.read_blocked_state(blocked_path)[1][-1]["host"] == "admin.test"

        # Fixed Content-Length body followed by an allowed request rewrites both separately.
        seen_requests.clear()
        resp2 = await send_pipelined(
            b"POST /a HTTP/1.1\r\nHost: app.test\r\nContent-Length: 5\r\n\r\nhello"
            b"GET /b HTTP/1.1\r\nHost: app.test\r\n\r\n"
        )
        assert len(seen_requests) == 2
        assert seen_requests[0].startswith(b"POST http://app.test/a HTTP/1.1\r\n")
        assert seen_requests[0].endswith(b"\r\n\r\nhello")
        assert seen_requests[1].startswith(b"GET http://app.test/b HTTP/1.1\r\n")
        assert b"http://app.test/a" in resp2 and b"http://app.test/b" in resp2

        # Fixed Content-Length body followed by an excluded request blocks the second.
        seen_requests.clear()
        await send_pipelined(
            b"POST /a HTTP/1.1\r\nHost: app.test\r\nContent-Length: 5\r\n\r\nhello"
            b"GET http://admin.test/secret HTTP/1.1\r\nHost: admin.test\r\n\r\n"
        )
        assert len(seen_requests) == 1
        assert b"admin.test" not in seen_requests[0]

        # Chunked body with hop-by-hop trailer followed by an allowed request.
        seen_requests.clear()
        resp3 = await send_pipelined(
            b"POST /c HTTP/1.1\r\nHost: app.test\r\nTransfer-Encoding: chunked\r\n"
            b"Connection: X-Hop\r\nX-Hop: drop-me\r\n\r\n"
            b"5;ext=1\r\nhello\r\n0\r\nX-Hop: drop-trailer\r\nX-Keep: ok\r\n\r\n"
            b"GET /d HTTP/1.1\r\nHost: app.test\r\n\r\n"
        )
        assert len(seen_requests) == 2
        assert seen_requests[0].startswith(b"POST http://app.test/c HTTP/1.1\r\n")
        assert b"X-Hop:" not in seen_requests[0] and b"drop-me" not in seen_requests[0]
        assert b"drop-trailer" not in seen_requests[0]
        assert seen_requests[0].endswith(b"\r\n\r\n5\r\nhello\r\n0\r\nX-Keep: ok\r\n\r\n")
        assert seen_requests[1].startswith(b"GET http://app.test/d HTTP/1.1\r\n")
        assert b"http://app.test/c" in resp3 and b"http://app.test/d" in resp3

        # Chunked body followed by an excluded request blocks the second.
        seen_requests.clear()
        await send_pipelined(
            b"POST /c HTTP/1.1\r\nHost: app.test\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n0\r\n\r\n"
            b"GET http://admin.test/secret HTTP/1.1\r\nHost: admin.test\r\n\r\n"
        )
        assert len(seen_requests) == 1
        assert b"admin.test" not in seen_requests[0]

        # Non-HTTP pipelined request after a valid request is dropped, never relayed raw.
        seen_requests.clear()
        await send_pipelined(
            b"GET /one HTTP/1.1\r\nHost: app.test\r\n\r\n"
            b"CONNECT other.test:443 HTTP/1.1\r\nHost: other.test:443\r\n\r\n"
        )
        assert len(seen_requests) == 1
        assert b"other.test" not in seen_requests[0]
    finally:
        proxy_server.close()
        up_server.close()
        await proxy_server.wait_closed()
        await up_server.wait_closed()


async def test_pipelined_request_stops_if_address_exclusion_added_between_requests(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions([], path)
    seen_requests: list[bytes] = []

    async def fake_upstream(up_reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter):
        try:
            head = await up_reader.readuntil(b"\r\n\r\n")
            seen_requests.append(head)
            mod.write_exclusions(["10.0.0.0/24"], path)
            up_writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 2\r\n\r\nok")
            await up_writer.drain()
        finally:
            up_writer.close()

    up_server = await asyncio.start_server(fake_upstream, "127.0.0.1", 0)
    up_port = up_server.sockets[0].getsockname()[1]
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        resolve=lambda _h: asyncio.sleep(0, result=["192.0.2.10"]),
        upstream=mod.UpstreamProxy(scheme="http", host="127.0.0.1", port=up_port),
    )
    proxy_server = await proxy.start("127.0.0.1", 0)
    proxy_port = proxy_server.sockets[0].getsockname()[1]
    try:
        r, w = await asyncio.open_connection("127.0.0.1", proxy_port)
        w.write(b"\x05\x01\x00")
        await w.drain()
        assert await r.readexactly(2) == b"\x05\x00"
        host = b"app.test"
        w.write(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (80).to_bytes(2, "big"))
        await w.drain()
        assert (await r.readexactly(10))[:4] == b"\x05\x00\x00\x01"
        w.write(
            b"GET /one HTTP/1.1\r\nHost: app.test\r\n\r\n"
            b"GET /two HTTP/1.1\r\nHost: app.test\r\n\r\n"
        )
        await w.drain()
        resp = await asyncio.wait_for(r.read(), 2)
        w.close()
        assert resp.endswith(b"\r\n\r\nok")
        assert len(seen_requests) == 1
        assert seen_requests[0].startswith(b"GET http://app.test/one HTTP/1.1\r\n")
    finally:
        proxy_server.close()
        up_server.close()
        await proxy_server.wait_closed()
        await up_server.wait_closed()


async def test_plain_http_drops_connection_named_and_hop_by_hop_headers(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        ["admin.test"],
        {},
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok",
    )
    reader, writer = _socks_client("app.test", 80)
    reader.feed_data(
        b"GET /page HTTP/1.1\r\n"
        b"Host: app.test\r\n"
        b"Connection: X-Custom-Hop, X-Other\r\n"
        b"Connection: keep-alive\r\n"
        b"X-Custom-Hop: secret1\r\n"
        b"X-Other: secret2\r\n"
        b"TE: trailers\r\n"
        b"Trailer: X-End\r\n"
        b"Proxy-Authenticate: Basic realm=x\r\n"
        b"X-Keep: yes\r\n\r\n"
    )
    reader.feed_eof()
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)
    sent = seen.writers[0].data
    assert sent.startswith(b"GET http://app.test/page HTTP/1.1\r\n")
    assert b"X-Custom-Hop" not in sent and b"secret1" not in sent
    assert b"X-Other" not in sent and b"secret2" not in sent
    assert b"TE:" not in sent and b"Trailer:" not in sent and b"Proxy-Authenticate:" not in sent
    assert b"X-Keep: yes\r\n" in sent
    assert sent.count(b"Connection:") == 1 and b"Connection: close\r\n" in sent
    await _drop_tunnel(task)


@pytest.mark.parametrize("request_bytes, expect_blocked", [
    (b"GET / HTTP/1.1\r\nHost: admin.test\r\n\r\n", "admin.test"),
    (b"GET http://admin.test/secret HTTP/1.1\r\nHost: app.test\r\n\r\n", "admin.test"),
    (b"GET http://other.test/secret HTTP/1.1\r\nHost: app.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost: app.test\r\nUpgrade: websocket\r\nHost: admin.test\r\n\r\n", "admin.test"),
    (b"GET / HTTP/1.1\r\nHost: app.test\r\nHost: app.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost: app.test\r\nUpgrade: websocket\r\nHost: app.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost: app.test\r\n admin.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost:\r\n admin.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nX-Note: ok\r\n continued\r\nHost: app.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost: user@admin.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost : admin.test\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost: app.test\r\nConnection: Host\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\nHost: app.test\r\nConnection: Content-Length\r\nContent-Length: 0\r\n\r\n", None),
    (b"POST / HTTP/1.1\r\nHost: app.test\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\nhello", None),
    (b"POST / HTTP/1.1\r\nHost: app.test\r\nTransfer-Encoding: gzip, chunked\r\n\r\n0\r\n\r\n", None),
    (b"POST / HTTP/1.1\r\nHost: app.test\r\nContent-Length: +5\r\n\r\nhello", None),
    (b"POST / HTTP/1.1\r\nHost: app.test\r\nContent-Length: 5\r\nContent-Length: 5\r\n\r\nhello", None),
])
async def test_plain_http_refuses_excluded_host_or_mismatched_target_before_dialling(
    tmp_path, request_bytes, expect_blocked
):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["admin.test"], {})
    blocked_path = str(tmp_path / "blocked.json")
    reader, writer = _socks_client("app.test", 80)
    reader.feed_data(request_bytes)
    await asyncio.wait_for(proxy.handle(reader, writer), 2)
    assert seen.dialled == [] and writer.closed
    entries = mod.read_blocked_state(blocked_path)[1]
    if expect_blocked is not None:
        assert entries and entries[-1]["host"] == expect_blocked
    else:
        assert entries == []


async def test_malformed_chunk_size_stops_before_trailing_pipelined_request(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["admin.test"], {})
    reader, writer = _socks_client("app.test", 80)
    reader.feed_data(
        b"POST /c HTTP/1.1\r\nHost: app.test\r\nTransfer-Encoding: chunked\r\n\r\n"
        b"zz\r\nGET http://admin.test/secret HTTP/1.1\r\nHost: admin.test\r\n\r\n"
    )
    await asyncio.wait_for(proxy.handle(reader, writer), 2)
    assert len(seen.writers) == 1
    assert b"admin.test" not in seen.writers[0].data
    assert writer.closed


@pytest.mark.parametrize("port, payload", [
    (8443, b"\x16\x03\x01\x00\x05hello"),
    (80, b"GET /ws HTTP/1.1\r\nHost: app.test\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n"),
])
async def test_non_http_and_upgrade_on_non_443_port_fall_back_to_connect(tmp_path, port, payload):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, ["admin.test"], {}, b"HTTP/1.1 200 Connection Established\r\n\r\n")
    reader, writer = _socks_client("app.test", port)
    reader.feed_data(payload)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)
    expected_prefix = f"CONNECT app.test:{port} HTTP/1.1\r\n".encode()
    assert seen.writers[0].data.startswith(expected_prefix)
    assert seen.writers[0].data.endswith(b"\r\n\r\n" + payload)
    await _drop_tunnel(task)


async def test_socks5_upstream_on_port_80_is_not_rewritten(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        ["admin.test"],
        {},
        b"\x05\x00\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50",
        scheme="socks5",
    )
    req = b"GET /page HTTP/1.1\r\nHost: app.test\r\n\r\n"
    reader, writer = _socks_client("app.test", 80)
    reader.feed_data(req)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(50):
        await asyncio.sleep(0)
    assert seen.writers[0].data.startswith(b"\x05\x01\x00\x05\x01\x00\x03\x08app.test\x00\x50")
    assert seen.writers[0].data.endswith(req)
    await _drop_tunnel(task)


async def test_plain_http_excluded_while_waiting_for_request_never_dials_upstream(tmp_path):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    proxy, seen = _upstream_proxy(mod, tmp_path, [], {})
    reader, writer = _socks_client("app.test", 80)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(20):
        await asyncio.sleep(0)
    assert writer.data[:4] == b"\x05\x00\x05\x00" and seen.dialled == []
    mod.write_exclusions(["app.test"], seen.path)
    proxy.close_excluded()
    await asyncio.wait_for(task, 2)
    assert seen.dialled == [] and writer.closed and proxy.tunnels == {}


@pytest.mark.parametrize("added, resolved, expect_blocked", [
    ("app.test", [], "app.test"),
    ("10.0.0.0/24", ["10.0.0.5"], "app.test (10.0.0.5)"),
    ("10.0.0.0/24", ["192.0.2.10"], None),
])
async def test_plain_http_rechecks_exclusions_after_opening_upstream(tmp_path, added, resolved, expect_blocked):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions([], path)
    up_writer = _Writer()
    opened = asyncio.Event()

    async def connect(_address, _port, **_kw):
        opened.set()
        await asyncio.sleep(0)
        mod.write_exclusions([added], path)
        return asyncio.StreamReader(), up_writer

    async def resolve(_host):
        return resolved

    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        resolve=resolve,
        connect=connect,
        upstream=mod.UpstreamProxy(scheme="http", host="egress.local", port=8080),
    )
    reader, writer = _socks_client("app.test", 80)
    reader.feed_data(b"GET /page HTTP/1.1\r\nHost: app.test\r\n\r\n")
    await asyncio.wait_for(proxy.handle(reader, writer), 2)
    assert opened.is_set()
    assert up_writer.data == b"" and up_writer.closed and writer.closed
    entries = mod.read_blocked_state(blocked_path)[1]
    if expect_blocked is not None:
        assert entries and entries[-1]["host"] == expect_blocked
    else:
        assert entries == []


async def test_pipelined_response_strips_close_and_hop_headers_and_stops_on_close_delimited(tmp_path):
    import http.client
    import io
    import socket

    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    blocked_path = str(tmp_path / "blocked.json")
    mod.write_exclusions(["admin.test"], path)
    mode = "self_delimited"
    seen_requests: list[bytes] = []

    class _SharedStream:
        def __init__(self, data: bytes) -> None:
            self._buf = io.BytesIO(data)

        def read(self, size: int = -1) -> bytes:
            return self._buf.read(size)

        def readline(self, size: int = -1) -> bytes:
            return self._buf.readline(size)

        def readinto(self, b) -> int:
            return self._buf.readinto(b)

        def close(self) -> None:
            pass

    class _SharedSocket:
        def __init__(self, stream: _SharedStream) -> None:
            self._stream = stream

        def makefile(self, _mode: str) -> _SharedStream:
            return self._stream

    async def fake_upstream(up_reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter):
        try:
            head = await up_reader.readuntil(b"\r\n\r\n")
            seen_requests.append(head)
            if mode == "self_delimited":
                if b"GET http://app.test/one " in head:
                    up_writer.write(
                        b"HTTP/1.1 200 OK\r\n"
                        b"Content-Length: 3\r\n"
                        b"Connection: close, X-Custom-Hop\r\n"
                        b"X-Custom-Hop: drop-me\r\n"
                        b"X-Keep: yes\r\n\r\nONE"
                    )
                else:
                    up_writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nTWO"
                    )
            else:
                if b"GET http://app.test/one " in head:
                    up_writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nONE")
                else:
                    up_writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nTWO")
            await up_writer.drain()
        finally:
            up_writer.close()

    up_server = await asyncio.start_server(fake_upstream, "127.0.0.1", 0)
    up_port = up_server.sockets[0].getsockname()[1]
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(blocked_path),
        upstream=mod.UpstreamProxy(scheme="http", host="127.0.0.1", port=up_port),
    )
    proxy_server = await proxy.start("127.0.0.1", 0)
    proxy_port = proxy_server.sockets[0].getsockname()[1]

    def collect_response(payload: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", proxy_port), timeout=2) as sock:
            sock.sendall(b"\x05\x01\x00")
            assert sock.recv(2) == b"\x05\x00"
            host = b"app.test"
            sock.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (80).to_bytes(2, "big"))
            assert sock.recv(10)[:4] == b"\x05\x00\x00\x01"
            sock.sendall(payload)
            chunks: list[bytes] = []
            while data := sock.recv(65536):
                chunks.append(data)
            return b"".join(chunks)

    pipelined = (
        b"GET /one HTTP/1.1\r\nHost: app.test\r\n\r\n"
        b"GET /two HTTP/1.1\r\nHost: app.test\r\n\r\n"
    )
    try:
        # Self-delimited pipelined response strips Connection: close and nominated hop headers.
        raw = await asyncio.to_thread(collect_response, pipelined)
        stream = _SharedStream(raw)
        shared = _SharedSocket(stream)
        r1 = http.client.HTTPResponse(shared)
        r1.begin()
        assert (r1.will_close, r1.getheader("Connection"), r1.getheader("X-Custom-Hop"), r1.getheader("X-Keep")) == (
            False,
            None,
            None,
            "yes",
        )
        assert r1.read() == b"ONE"
        r2 = http.client.HTTPResponse(shared)
        r2.begin()
        assert (r2.status, r2.will_close, r2.getheader("Connection"), r2.read()) == (200, True, "close", b"TWO")
        assert stream.read() == b""
        assert len(seen_requests) == 2

        # Close-delimited response closes client without forwarding or appending the second request.
        mode = "close_delimited"
        seen_requests.clear()
        raw_close = await asyncio.to_thread(collect_response, pipelined)
        r_close = http.client.HTTPResponse(_SharedSocket(_SharedStream(raw_close)))
        r_close.begin()
        assert r_close.read() == b"ONE"
        assert len(seen_requests) == 1
    finally:
        proxy_server.close()
        up_server.close()
        await proxy_server.wait_closed()
        await up_server.wait_closed()


@pytest.mark.parametrize("upstream_conn", [
    b"",
    b"Connection: keep-alive\r\n",
    b"Connection: close\r\n",
])
async def test_single_self_delimited_response_advertises_connection_close(tmp_path, upstream_conn):
    import http.client
    import io
    import socket

    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    path = str(tmp_path / "exclusions.json")
    mod.write_exclusions(["admin.test"], path)

    async def fake_upstream(up_reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter):
        try:
            await up_reader.readuntil(b"\r\n\r\n")
            up_writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n" + upstream_conn + b"\r\nONE")
            await up_writer.drain()
        finally:
            up_writer.close()

    up_server = await asyncio.start_server(fake_upstream, "127.0.0.1", 0)
    up_port = up_server.sockets[0].getsockname()[1]
    proxy = mod.ExclusionProxy(
        mod.ExclusionStore(path),
        mod.BlockedLog(str(tmp_path / "blocked.json")),
        upstream=mod.UpstreamProxy(scheme="http", host="127.0.0.1", port=up_port),
    )
    proxy_server = await proxy.start("127.0.0.1", 0)
    proxy_port = proxy_server.sockets[0].getsockname()[1]

    class _BufSocket:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def makefile(self, _mode: str) -> io.BytesIO:
            return io.BytesIO(self._data)

    def fetch() -> bytes:
        with socket.create_connection(("127.0.0.1", proxy_port), timeout=2) as sock:
            sock.sendall(b"\x05\x01\x00")
            assert sock.recv(2) == b"\x05\x00"
            host = b"app.test"
            sock.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (80).to_bytes(2, "big"))
            assert sock.recv(10)[:4] == b"\x05\x00\x00\x01"
            sock.sendall(b"GET /one HTTP/1.1\r\nHost: app.test\r\n\r\n")
            chunks: list[bytes] = []
            while data := sock.recv(65536):
                chunks.append(data)
            return b"".join(chunks)

    try:
        raw = await asyncio.to_thread(fetch)
        resp = http.client.HTTPResponse(_BufSocket(raw))
        resp.begin()
        assert resp.will_close is True
        assert resp.getheader("Connection") == "close"
        assert resp.read() == b"ONE"
    finally:
        proxy_server.close()
        up_server.close()
        await proxy_server.wait_closed()
        await up_server.wait_closed()


@pytest.mark.parametrize("port, greeting", [
    (21, b"220 FTP ready\r\n"),
    (2121, b"220 Custom greeting\r\n"),
])
async def test_server_first_protocol_uses_connect_without_client_bytes(tmp_path, monkeypatch, port, greeting):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    monkeypatch.setattr(mod, "CONNECT_SECONDS", 0.05)
    proxy, seen = _upstream_proxy(
        mod,
        tmp_path,
        ["admin.test"],
        {},
        b"HTTP/1.1 200 Connection Established\r\n\r\n" + greeting,
    )
    reader, writer = _socks_client("app.test", port)
    task = asyncio.create_task(proxy.handle(reader, writer))
    for _ in range(30):
        if greeting in writer.data:
            break
        await asyncio.sleep(0.01)
    assert seen.dialled == [("egress.local", 8080)]
    expected_connect = f"CONNECT app.test:{port} HTTP/1.1\r\n".encode()
    assert seen.writers[0].data == expected_connect + f"Host: app.test:{port}\r\n\r\n".encode()
    assert writer.data[:4] == b"\x05\x00\x05\x00" and writer.data.endswith(greeting)
    await _drop_tunnel(task)

    blocked_path = str(tmp_path / "blocked.json")
    r_bad, w_bad = _socks_client("admin.test", port)
    await asyncio.wait_for(proxy.handle(r_bad, w_bad), 2)
    assert len(seen.dialled) == 1
    assert w_bad.data[:4] == b"\x05\x00\x05\x02" and w_bad.closed
    assert mod.read_blocked_state(blocked_path)[1][-1]["host"] == "admin.test"


async def test_idle_connect_fallback_rechecks_exclusions_before_dialling(tmp_path, monkeypatch):
    mod = _load_kali_module("rc_browser_exclusions", "rc_browser_exclusions.py")
    monkeypatch.setattr(mod, "CONNECT_SECONDS", 0.05)
    proxy, seen = _upstream_proxy(mod, tmp_path, [], {})
    blocked_path = str(tmp_path / "blocked.json")
    reader, writer = _socks_client("app.test", 2121)
    task = asyncio.create_task(proxy.handle(reader, writer))
    await asyncio.sleep(0.01)
    mod.write_exclusions(["app.test"], seen.path)
    await asyncio.wait_for(task, 2)
    assert seen.dialled == [] and writer.closed
    assert mod.read_blocked_state(blocked_path)[1][-1]["host"] == "app.test"
