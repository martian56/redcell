"""Unit tests for BrowserManager: command construction, lazy start, operator
control gating, and tolerant JSON parsing. No real browser or container."""

from redcell_core.engine.browser import BrowserManager


class _Res:
    def __init__(self, output: str) -> None:
        self.output = output


class FakeBackend:
    def __init__(self, output: str = '{"ok": true}') -> None:
        self.commands: list[str] = []
        self.output = output

    async def run(self, cmd: str, **kw):
        self.commands.append(cmd)
        return _Res(self.output)


def _mgr(output='{"ok": true}'):
    be = FakeBackend(output)
    return BrowserManager(be, "ses-1"), be


async def test_ensure_started_runs_once():
    m, be = _mgr()
    await m.ensure_started()
    await m.ensure_started()
    assert be.commands.count("rc-browserd start") == 1


async def test_open_runs_rc_browser_and_parses_json():
    m, be = _mgr('{"ok": true, "url": "https://x", "title": "X"}')
    out = await m.open("https://x")
    assert out["url"] == "https://x"
    assert any(c.startswith("rc-browser open ") for c in be.commands)


async def test_operator_control_blocks_agent_actions():
    m, be = _mgr()
    m.set_owner("operator")
    out = await m.open("https://x")
    assert out == {"status": "operator_has_control"}
    assert not any(c.startswith("rc-browser") for c in be.commands)


async def test_releasing_control_lets_agent_act_again():
    m, be = _mgr()
    m.set_owner("operator")
    await m.open("https://x")
    m.set_owner("agent")
    await m.open("https://y")
    assert any("rc-browser open" in c for c in be.commands)


async def test_type_with_submit_includes_flag_and_quotes_spaces():
    m, be = _mgr()
    await m.type("#q", "a b", submit=True)
    cmd = next(c for c in be.commands if c.startswith("rc-browser type"))
    assert "--submit" in cmd
    assert "'a b'" in cmd


async def test_stop_runs_rc_browserd_stop():
    m, be = _mgr()
    await m.ensure_started()
    await m.stop()
    assert "rc-browserd stop" in be.commands


async def test_parse_tolerates_log_noise_before_json():
    m, be = _mgr('boot log line\nanother\n{"ok": true, "url": "u"}')
    out = await m.read()
    assert out["url"] == "u"


# ---- runner dispatch routing ----

from redcell_core.engine.runner import LiveRunner  # noqa: E402


class FakeBrowser:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.owner = "agent"

    def set_owner(self, owner):
        self.owner = owner

    async def open(self, url):
        self.calls.append(("open", url))
        return {"ok": True, "url": url}

    async def click(self, selector):
        self.calls.append(("click", selector))
        return {"ok": True}

    async def type(self, selector, text, submit=False):
        self.calls.append(("type", selector, text, submit))
        return {"ok": True}

    async def read(self):
        self.calls.append(("read",))
        return {"ok": True, "text": "hi"}

    async def screenshot(self):
        self.calls.append(("screenshot",))
        return {"ok": True, "b64": "AAAA"}


def _runner_with_browser():
    r = LiveRunner(bus=None, run_id="run-1")
    r._browser = FakeBrowser()
    return r


async def test_dispatch_browser_open_routes():
    r = _runner_with_browser()
    out = await r._dispatch_browser("browser_open", {"url": "https://x"})
    assert out["url"] == "https://x"
    assert r._browser.calls == [("open", "https://x")]


async def test_dispatch_browser_type_passes_submit():
    r = _runner_with_browser()
    await r._dispatch_browser("browser_type", {"selector": "#q", "text": "hi", "submit": True})
    assert r._browser.calls[-1] == ("type", "#q", "hi", True)


async def test_dispatch_browser_screenshot_persists_and_strips_blob(monkeypatch):
    r = _runner_with_browser()
    recorded: list[dict] = []
    puts: list[tuple] = []

    async def fake_loot(args):
        recorded.append(args)

    async def fake_put(bucket, key, data, content_type):
        puts.append((bucket, key, content_type))

    monkeypatch.setattr(r, "_record_loot", fake_loot)
    monkeypatch.setattr("redcell_core.engine.runner.storage.put", fake_put)
    out = await r._dispatch_browser("browser_screenshot", {})
    assert out["ok"] is True and out["captured"] is True
    assert "b64" not in out
    assert out["artifact"]  # a stable reference the operator can fetch
    assert puts and puts[0][0].endswith("loot") and puts[0][2] == "image/png"
    assert recorded and recorded[0]["value"] == out["artifact"]


async def test_dispatch_browser_unavailable_returns_error():
    r = LiveRunner(bus=None, run_id="run-1")
    out = await r._dispatch_browser("browser_open", {"url": "x"})
    assert "error" in out


def test_browser_channel_name():
    from redcell_core.bus import browser_channel
    assert browser_channel("ses-1") == "browser:ses-1"


# ---- response metadata, cookies, storage, eval, network ----

import asyncio  # noqa: E402
import json  # noqa: E402

from redcell_core.engine import browser as bmod  # noqa: E402
from redcell_core.engine.tools import EXECUTOR_TOOLS  # noqa: E402

_OPEN_RAW = {
    "ok": True, "url": "https://app.test/home", "title": "Home", "status": 200,
    "redirects": [{"url": "http://app.test/", "status": 301, "location": "https://app.test/home"}],
    "headers_raw": [
        {"name": "Content-Type", "value": "text/html"},
        {"name": "Server", "value": "nginx"},
        {"name": "X-Frame-Options", "value": "DENY"},
        {"name": "Access-Control-Allow-Origin", "value": "*"},
        {"name": "Set-Cookie", "value": "sid=SECRETVALUE123; Path=/; HttpOnly; Secure; SameSite=Lax"},
        {"name": "Set-Cookie", "value": "pref=dark; Max-Age=3600"},
        {"name": "Date", "value": "Mon"},
        {"name": "Vary", "value": "Accept"},
    ],
}


def test_select_headers_keeps_security_headers_only():
    headers, cookies = bmod.select_headers(_OPEN_RAW["headers_raw"])
    assert headers == {"content-type": "text/html", "server": "nginx", "x-frame-options": "DENY",
                       "access-control-allow-origin": "*"}
    assert [c["name"] for c in cookies] == ["sid", "pref"]


def test_parse_set_cookie_flags_without_value():
    c = bmod.parse_set_cookie("sid=SECRETVALUE123; Path=/; HttpOnly; Secure; SameSite=Lax; Domain=.app.test")
    assert c["name"] == "sid"
    assert c["httponly"] and c["secure"]
    assert c["samesite"] == "Lax" and c["path"] == "/" and c["domain"] == ".app.test"
    assert "SECRETVALUE123" not in json.dumps(c)
    bare = bmod.parse_set_cookie("pref=dark; Max-Age=3600")
    assert not bare["httponly"] and not bare["secure"] and bare["samesite"] is None
    assert bare["max_age"] == "3600"


def test_set_cookie_joined_by_newline_is_split():
    _, cookies = bmod.select_headers([{"name": "set-cookie", "value": "a=1; Secure\nb=2; HttpOnly"}])
    assert [(c["name"], c["secure"], c["httponly"]) for c in cookies] == [("a", True, False), ("b", False, True)]


def test_repeated_headers_are_joined_and_capped():
    headers, _ = bmod.select_headers([{"name": "cache-control", "value": "no-store"},
                                      {"name": "Cache-Control", "value": "private"},
                                      {"name": "content-security-policy", "value": "x" * 5000}])
    assert headers["cache-control"] == "no-store, private"
    assert len(headers["content-security-policy"]) == bmod.HEADER_VALUE_CHARS


async def test_open_adds_metadata_and_keeps_existing_shape():
    m, _ = _mgr(json.dumps(_OPEN_RAW))
    out = await m.open("http://app.test/")
    assert out["ok"] is True and out["url"] == "https://app.test/home" and out["title"] == "Home"
    assert out["final_url"] == out["url"] and out["status"] == 200
    assert out["redirects"][0]["status"] == 301
    assert "headers_raw" not in out
    assert out["headers"]["x-frame-options"] == "DENY"
    assert out["set_cookies"][0]["httponly"] is True
    assert "SECRETVALUE123" not in json.dumps(out)
    assert set(out["missing_headers"]) == {"content-security-policy", "x-content-type-options",
                                          "referrer-policy", "strict-transport-security"}


async def test_open_from_old_helper_is_unchanged():
    m, _ = _mgr('{"ok": true, "url": "https://x", "title": "X"}')
    assert await m.open("https://x") == {"ok": True, "url": "https://x", "title": "X"}


async def test_click_navigation_carries_metadata():
    raw = {"ok": True, "url": "https://app.test/dash", "navigated": True, "status": 302,
           "headers_raw": [{"name": "Location", "value": "/dash"}], "redirects": []}
    m, _ = _mgr(json.dumps(raw))
    out = await m.click("#go")
    assert out["status"] == 302 and out["headers"]["location"] == "/dash"


async def test_redirect_chain_is_capped():
    raw = dict(_OPEN_RAW, redirects=[{"url": f"https://app.test/{i}", "status": 302} for i in range(30)])
    m, _ = _mgr(json.dumps(raw))
    out = await m.open("https://app.test/0")
    assert len(out["redirects"]) == bmod.MAX_REDIRECTS


async def test_unknown_action_from_old_image_explains_itself():
    m, _ = _mgr('{"ok": false, "error": "unknown action cookies"}')
    out = await m.cookies()
    assert out["ok"] is False and "redcell-kali" in out["error"]


async def test_cookies_truncate_values_and_report_flags():
    raw = {"ok": True, "url": "https://app.test/", "cookies": [
        {"name": "sid", "value": "abcdefghijklmnopqrstuvwxyz", "domain": "app.test", "path": "/",
         "expires": -1, "httpOnly": True, "secure": True, "sameSite": "Strict"},
        {"name": "remember", "value": "0123456789ABCDEF", "value_length": 64, "domain": ".app.test",
         "path": "/", "expires": 1900000000.5, "httpOnly": False, "secure": False, "sameSite": "None"},
    ]}
    m, _ = _mgr(json.dumps(raw))
    out = await m.cookies()
    sid, rem = out["cookies"]
    assert sid["value_prefix"] == "abcdefghijkl" and sid["value_length"] == 26
    assert sid["session"] is True and sid["expires"] is None
    assert sid["httponly"] and sid["secure"] and sid["samesite"] == "Strict"
    assert rem["value_prefix"] == "0123456789AB" and rem["value_length"] == 64
    assert rem["expires"] == 1900000000 and rem["session"] is False
    assert "mnopqrstuvwxyz" not in json.dumps(out)
    assert out["origin"] == "https://app.test" and out["count"] == 2


def test_token_flagging():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig"
    assert bmod.token_reasons("theme", jwt) == ["jwt"]
    assert bmod.token_reasons("access_token", "x") == ["name"]
    assert bmod.token_reasons("user", '{"refresh_token": "abc"}') == ["token_field"]
    assert bmod.token_reasons("apiKey", "") == ["name"]
    assert bmod.token_reasons("theme", "dark") == []


async def test_storage_truncates_and_flags():
    raw = {"ok": True, "url": "https://app.test/", "origin": "https://app.test",
           "local": {"count": 2, "items": [
               {"key": "auth", "value": "y" * 400, "length": 900},
               {"key": "theme", "value": "dark", "length": 4}]},
           "session": {"count": 1, "items": [
               {"key": "state", "value": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.x", "length": 37}]}}
    m, _ = _mgr(json.dumps(raw))
    out = await m.storage()
    auth, theme = out["local_storage"]["items"]
    assert len(auth["value"]) == bmod.STORAGE_VALUE_CHARS and auth["length"] == 900 and auth["truncated"]
    assert auth["looks_sensitive"] == ["name"]
    assert "looks_sensitive" not in theme and theme["truncated"] is False
    assert out["session_storage"]["items"][0]["looks_sensitive"] == ["jwt"]
    assert out["flagged"] == ["localStorage:auth", "sessionStorage:state"]


async def test_storage_keeps_flagged_entries_within_the_result_limit():
    cache = [{"key": f"cache{i}", "value": "x" * 300, "length": 300} for i in range(45)]
    token = {"key": "access_token", "value": "abc", "length": 3}
    raw = {"ok": True, "url": "https://app.test/", "origin": "https://app.test",
           "local": {"count": 46, "items": [*cache, token]}, "session": {"count": 0, "items": []}}
    m, _ = _mgr(json.dumps(raw))
    out = await m.storage()
    local = out["local_storage"]
    assert len(json.dumps(out)) <= bmod.result_limit("browser_storage")
    assert out["flagged"] == ["localStorage:access_token"]
    assert local["items"][0]["key"] == "access_token"
    assert local["omitted"] == local["count"] - len(local["items"]) > 0


async def test_storage_fits_when_every_entry_is_flagged():
    items = [{"key": f"token{i}" + "k" * 200, "value": "y" * 300, "length": 300} for i in range(50)]
    raw = {"ok": True, "url": "https://app.test/", "origin": "https://app.test",
           "local": {"count": 50, "items": items}, "session": {"count": 50, "items": items}}
    m, _ = _mgr(json.dumps(raw))
    out = await m.storage()
    assert len(json.dumps(out)) <= bmod.result_limit("browser_storage")
    rows = out["local_storage"]["items"] + out["session_storage"]["items"]
    assert rows and len(out["flagged"]) == len(rows)
    assert len(out["flagged"]) + out["flagged_omitted"] == 100


async def test_storage_keeps_a_token_past_the_item_limit():
    cache = [{"key": f"cache{i}", "value": "v", "length": 1} for i in range(60)]
    token = {"key": "access_token", "value": "abc", "length": 3}
    raw = {"ok": True, "url": "https://app.test/", "origin": "https://app.test",
           "local": {"count": 61, "items": [*cache, token]}, "session": {"count": 0, "items": []}}
    m, _ = _mgr(json.dumps(raw))
    out = await m.storage()
    local = out["local_storage"]
    assert out["flagged"] == ["localStorage:access_token"]
    assert local["items"][0]["key"] == "access_token"
    assert len(local["items"]) + local["omitted"] == local["count"]


async def test_storage_counts_sensitive_entries_past_the_item_limit():
    items = [{"key": f"token{i}", "value": "v", "length": 1} for i in range(60)]
    raw = {"ok": True, "url": "https://app.test/", "origin": "https://app.test",
           "local": {"count": 60, "items": items}, "session": {"count": 0, "items": []}}
    m, _ = _mgr(json.dumps(raw))
    out = await m.storage()
    local = out["local_storage"]
    assert len(local["items"]) + local["omitted"] == 60
    assert len(out["flagged"]) + out["flagged_omitted"] == 60


async def test_eval_result_is_capped():
    raw = {"ok": True, "url": "https://app.test/", "type": "string", "result": "z" * 4100, "length": 9000}
    m, be = _mgr(json.dumps(raw))
    out = await m.evaluate("document.body.innerHTML", "https://app.test")
    assert len(out["result"]) == bmod.EVAL_RESULT_CHARS and out["truncated"] is True and out["length"] == 9000
    cmd = next(c for c in be.commands if c.startswith("rc-browser eval"))
    assert cmd.endswith("https://app.test")


async def test_eval_wall_timeout(monkeypatch):
    class SlowBackend(FakeBackend):
        async def run(self, cmd, **kw):
            if cmd.startswith("rc-browser"):
                await asyncio.sleep(5)
            return _Res('{"ok": true}')

    monkeypatch.setattr(bmod, "EVAL_WALL_SECONDS", 0.05)
    m = BrowserManager(SlowBackend(), "ses-1")
    out = await m.evaluate("while(true){}", "https://app.test")
    assert out["ok"] is False and "did not finish" in out["error"]


def _netlog(n=150):
    entries = []
    for i in range(n):
        entries.append({"method": "POST" if i % 10 == 0 else "GET",
                        "url": f"https://app.test/{'api/item' if i % 3 == 0 else 'static/a.js'}?i={i}",
                        "status": 500 if i % 7 == 0 else 200,
                        "resource_type": "fetch" if i % 3 == 0 else "script",
                        "request_content_type": "application/json" if i % 10 == 0 else "",
                        "has_body": i % 10 == 0, "response_content_type": "application/json",
                        "size": 10, "ts": i})
    return {"ok": True, "page_url": "https://app.test/", "capturing": True, "entries": entries}


def test_network_caps_to_last_100():
    out = bmod.network_view(_netlog(150))
    assert out["captured"] == 150 and out["matched"] == 150
    assert out["returned"] <= bmod.NETWORK_MAX_ENTRIES
    assert out["entries"][-1]["url"].endswith("i=149")
    assert out["returned"] + out["omitted_oldest"] == 150
    assert len(json.dumps(out["entries"])) <= bmod.NETWORK_RESULT_CHARS


def test_network_filters():
    log = _netlog(60)
    posts = bmod.network_view(log, method="post")
    assert posts["matched"] == 6 and all(e["method"] == "POST" and e["has_body"] for e in posts["entries"])
    api = bmod.network_view(log, url_contains="/API/")
    assert api["matched"] == 20 and all("/api/" in e["url"] for e in api["entries"])
    errs = bmod.network_view(log, status_min=400)
    assert errs["matched"] == 9 and all(e["status"] >= 400 for e in errs["entries"])
    xhr = bmod.network_view(log, only_xhr=True)
    assert xhr["matched"] == 20 and all(e["resource_type"] == "fetch" for e in xhr["entries"])
    pending = bmod.network_view({"ok": True, "entries": [{"method": "GET", "url": "u", "status": None}]},
                                status_min=200)
    assert pending["matched"] == 0


async def test_network_reads_helper_log():
    m, be = _mgr(json.dumps(_netlog(5)))
    out = await m.network(only_xhr=True)
    assert out["ok"] and out["matched"] == 2
    assert "rc-browser network" in be.commands


def test_new_browser_tools_are_executor_tools():
    names = {t["function"]["name"] for t in EXECUTOR_TOOLS}
    assert {"browser_open", "browser_click", "browser_type", "browser_read", "browser_screenshot",
            "browser_cookies", "browser_storage", "browser_eval", "browser_network"} <= names
    for t in EXECUTOR_TOOLS:
        assert "\u2014" not in json.dumps(t, ensure_ascii=False)
    ev = next(t for t in EXECUTOR_TOOLS if t["function"]["name"] == "browser_eval")
    assert ev["function"]["parameters"]["required"] == ["expression"]


def test_result_limits_fit_shaped_results():
    assert bmod.result_limit("browser_read") == bmod.READ_RESULT_CHARS
    assert bmod.result_limit("browser_read") > bmod.READ_TEXT_CHARS
    assert bmod.result_limit("browser_eval") > bmod.EVAL_RESULT_CHARS
    assert bmod.result_limit("browser_network") > bmod.NETWORK_RESULT_CHARS


async def test_browser_read_keeps_links_and_inputs_within_result_limit():
    links = [{"text": "Admin", "href": "/admin"}, {"text": "Login", "href": "/login"}]
    inputs = [{"name": "username", "type": "text", "id": "user"}]
    payload = {
        "ok": True,
        "url": "https://app.test/",
        "title": "App",
        "text": "x" * 6000,
        "links": links,
        "inputs": inputs,
    }

    class _ReadBackend:
        async def run(self, _cmd, **_kw):
            return json.dumps(payload)

    mgr = bmod.BrowserManager(_ReadBackend(), "ses-read")
    mgr._started = True
    res = await mgr.read()
    serialized = json.dumps(res)[: bmod.result_limit("browser_read")]
    parsed = json.loads(serialized)
    assert parsed["ok"] is True
    assert parsed["links"] == links
    assert parsed["inputs"] == inputs
    assert parsed["captured_text_length"] == 6000
    assert parsed["text_truncated"] is True


def test_read_view_trims_text_further_when_links_and_inputs_are_large():
    links = [{"text": f"Link {i}", "href": f"/path/{i}/" + ("a" * 80)} for i in range(40)]
    inputs = [{"name": f"field_{i}", "type": "text", "id": f"id_{i}"} for i in range(25)]
    res = bmod.read_view({
        "ok": True,
        "url": "https://app.test/big",
        "title": "Big",
        "text": "y" * 6000,
        "links": links,
        "inputs": inputs,
    })
    serialized = json.dumps(res)
    assert len(serialized) <= bmod.result_limit("browser_read")
    parsed = json.loads(serialized)
    assert parsed["text_truncated"] is True
    assert parsed["links"] == links
    assert parsed["inputs"] == inputs


def test_read_view_keeps_a_good_part_of_a_long_cyrillic_text():
    links = [{"text": "Вход", "href": "/login"}]
    text = "Привет мир " * 550
    res = bmod.read_view({"ok": True, "url": "https://app.test/", "title": "Сайт", "text": text,
                          "links": links, "inputs": []})
    size = len(json.dumps(res))
    assert bmod.READ_RESULT_CHARS - 10 < size <= bmod.READ_RESULT_CHARS
    assert len(res["text"]) > 1000 and text.startswith(res["text"])
    assert res["text_truncated"] is True and res["links"] == links


def test_read_view_caps_one_very_long_link_and_keeps_the_rest():
    links = [{"text": "Logo", "href": "data:image/png;base64," + "A" * 50000},
             {"text": "Admin", "href": "/admin"}, {"text": "Login", "href": "/login"}]
    inputs = [{"name": "n" * 9000, "type": "text", "id": "i" * 9000}, {"name": "q", "type": "text", "id": None}]
    res = bmod.read_view({"ok": True, "url": "https://app.test/", "title": "App", "text": "z" * 3000,
                          "links": links, "inputs": inputs})
    assert len(json.dumps(res)) <= bmod.READ_RESULT_CHARS
    assert res["links"][0]["href"] == links[0]["href"][:bmod.NETWORK_URL_CHARS]
    assert res["links"][0]["truncated"] == ["href"]
    assert res["links"][1:] == links[1:]
    assert res["inputs"][0]["truncated"] == ["name", "id"]
    assert [len(res["inputs"][0][k]) for k in ("name", "id")] == [bmod.NETWORK_URL_CHARS] * 2
    assert res["inputs"][1] == inputs[1]
    assert res["text"] == "z" * 3000 and res["text_truncated"] is False


def test_read_view_keeps_long_values_whole_when_they_fit():
    links = [{"text": "Next", "href": "/next?state=" + "s" * 900}]
    inputs = [{"name": "q", "type": "text", "id": "i" * 301}]
    res = bmod.read_view({"ok": True, "url": "https://app.test/", "title": "App", "text": "w" * 6000,
                          "links": links, "inputs": inputs})
    assert res["links"] == links and res["inputs"] == inputs


def test_read_view_keeps_some_text_links_and_inputs_when_all_are_long():
    links = [{"text": "Ссылка" * 13, "href": f"/{i}/" + "a" * 5000} for i in range(40)]
    inputs = [{"name": "n" * 5000, "type": "text", "id": "i" * 5000} for _ in range(40)]
    res = bmod.read_view({"ok": True, "url": "https://app.test/" + "p" * 5000, "title": "т" * 5000,
                          "text": "w" * 6000, "links": links, "inputs": inputs})
    assert len(json.dumps(res)) <= bmod.READ_RESULT_CHARS
    assert len(res["text"]) >= bmod.READ_TEXT_MIN_CHARS - 2
    assert res["links"] and res["inputs"]
    assert res["links_truncated"] is True and res["inputs_truncated"] is True


def test_read_view_keeps_short_page_unchanged():
    res = bmod.read_view({
        "ok": True,
        "url": "https://app.test/small",
        "title": "Small",
        "text": "hello world",
        "links": [{"text": "Home", "href": "/"}],
        "inputs": [],
    })
    assert res["text"] == "hello world"
    assert res["captured_text_length"] == 11
    assert res["text_truncated"] is False
    assert res["links"] == [{"text": "Home", "href": "/"}]
    assert res["inputs"] == []


class DeepBrowser(FakeBrowser):
    def __init__(self, url="https://app.test/page"):
        super().__init__()
        self.url = url

    async def location(self):
        self.calls.append(("location",))
        return {"ok": True, "url": self.url}

    async def evaluate(self, expression, origin):
        self.calls.append(("eval", expression, origin))
        return {"ok": True, "result": "1"}

    async def cookies(self):
        self.calls.append(("cookies",))
        return {"ok": True, "cookies": []}

    async def storage(self):
        self.calls.append(("storage",))
        return {"ok": True}

    async def network(self, **kw):
        self.calls.append(("network", kw))
        return {"ok": True, "entries": []}


def _deep_runner(url="https://app.test/page", scope_list=None):
    r = LiveRunner(bus=None, run_id="run-1")
    r._browser = DeepBrowser(url)
    r.scope = scope_list if scope_list is not None else ["app.test"]
    events: list[str] = []

    async def fake_event(source, typ, text):
        events.append(text)

    r._event = fake_event
    return r, events


async def test_dispatch_eval_in_scope_runs_with_page_origin():
    r, _ = _deep_runner()
    out = await r._dispatch_browser("browser_eval", {"expression": "1"})
    assert out == {"ok": True, "result": "1"}
    assert r._browser.calls[-1] == ("eval", "1", "https://app.test")


async def test_dispatch_eval_refuses_out_of_scope_page():
    r, events = _deep_runner(url="https://evil.example/x")
    out = await r._dispatch_browser("browser_eval", {"expression": "document.cookie"})
    assert out["ok"] is False and "outside the session scope" in out["error"]
    assert not any(c[0] == "eval" for c in r._browser.calls)
    assert any("blocked browser_eval" in e for e in events)


async def test_dispatch_eval_refuses_non_web_page_even_with_open_scope():
    r, _ = _deep_runner(url="about:blank", scope_list=[])
    out = await r._dispatch_browser("browser_eval", {"expression": "1"})
    assert out["ok"] is False and "not an http(s) page" in out["error"]
    assert not any(c[0] == "eval" for c in r._browser.calls)


async def test_dispatch_eval_needs_expression():
    r, _ = _deep_runner()
    out = await r._dispatch_browser("browser_eval", {"expression": "  "})
    assert out["ok"] is False
    assert r._browser.calls == []


async def test_dispatch_eval_respects_operator_control():
    r, _ = _deep_runner()

    async def operator_loc():
        return {"status": "operator_has_control"}

    r._browser.location = operator_loc
    out = await r._dispatch_browser("browser_eval", {"expression": "1"})
    assert out == {"status": "operator_has_control"}


async def test_dispatch_network_passes_filters():
    r, _ = _deep_runner()
    await r._dispatch_browser("browser_network", {"method": "POST", "url_contains": "/api",
                                                  "status_min": "400", "only_xhr": True})
    assert r._browser.calls[-1] == ("network", {"method": "POST", "url_contains": "/api",
                                                "status_min": 400, "only_xhr": True})


async def test_dispatch_cookies_and_storage_route():
    r, _ = _deep_runner()
    await r._dispatch_browser("browser_cookies", {})
    await r._dispatch_browser("browser_storage", {})
    assert [c[0] for c in r._browser.calls] == ["cookies", "storage"]


async def test_network_restarts_dead_capture():
    m, be = _mgr('{"ok": true, "capturing": false, "page_url": "", "entries": []}')
    out = await m.network()
    assert out["ok"] and "restarted" in out["note"]
    assert be.commands.count("rc-browserd start") == 2


async def test_eval_gate_refuses_in_read_only_mode():
    from redcell_core.engine.run.browser_mobile import BrowserMobileMixin

    class R(BrowserMobileMixin):
        scope = ["localhost"]
        _engagement_mode = "read_only"

        async def _engagement_refuse(self, source, what, reason, audience="executor"):
            return f"blocked by the operator's engagement mode (read_only): {reason}"

    res = await R()._eval_gate("http://localhost:8081/")
    assert res["ok"] is False and "engagement mode" in res["error"]
