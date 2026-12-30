"""Session-scoped browser control. Boots the in-container browser stack lazily
(rc-browserd) and drives it through the rc-browser helper via backend.run, the
same path every other tool uses. While the operator holds control through the VNC
bridge, agent actions no-op so the two never fight for the cursor."""

from __future__ import annotations

import asyncio
import json
import re
import shlex
from typing import Any
from urllib.parse import urlsplit

SECURITY_HEADERS = frozenset({
    "content-security-policy", "content-security-policy-report-only", "strict-transport-security",
    "x-frame-options", "x-content-type-options", "referrer-policy", "permissions-policy", "server",
    "x-powered-by", "cache-control", "content-type", "location",
})
EXPECTED_HEADERS = ("content-security-policy", "x-frame-options", "x-content-type-options",
                    "referrer-policy")
HEADER_VALUE_CHARS = 600
MAX_REDIRECTS = 10
COOKIE_VALUE_CHARS = 12
MAX_COOKIES = 60
STORAGE_VALUE_CHARS = 200
MAX_STORAGE_ITEMS = 50
EVAL_RESULT_CHARS = 4000
EVAL_WALL_SECONDS = 25.0
READ_TEXT_CHARS = 4000
READ_RESULT_CHARS = 8000
READ_TEXT_MIN_CHARS = 800
READ_PAGE_URL_CHARS = 1000
NETWORK_MAX_ENTRIES = 100
NETWORK_RESULT_CHARS = 16000
NETWORK_URL_CHARS = 300
XHR_TYPES = frozenset({"xhr", "fetch"})

RESULT_CHARS = {
    "browser_open": 4000,
    "browser_click": 3000,
    "browser_type": 3000,
    "browser_read": READ_RESULT_CHARS,
    "browser_cookies": 6000,
    "browser_storage": 8000,
    "browser_eval": 5000,
    "browser_network": NETWORK_RESULT_CHARS + 1000,
}

_TOKEN_NAME = re.compile(r"token|secret|key|auth|jwt|bearer|passw|credential|session", re.I)
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_TOKEN_FIELD = re.compile(
    r"[\"'](?:access_?token|refresh_?token|id_?token|token|secret|api_?key|auth\w*)[\"']\s*:", re.I)


def result_limit(tool: str) -> int:
    return RESULT_CHARS.get(tool, 2000)


def page_origin(url: str) -> str:
    try:
        parts = urlsplit(url or "")
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    default = 443 if parts.scheme == "https" else 80
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{host}" + ("" if (port or default) == default else f":{port}")


def parse_set_cookie(raw: str) -> dict[str, Any]:
    parts = [p.strip() for p in (raw or "").split(";")]
    name = parts[0].split("=", 1)[0].strip() if parts else ""
    out: dict[str, Any] = {"name": name[:120], "httponly": False, "secure": False, "samesite": None,
                           "domain": None, "path": None, "expires": None, "max_age": None,
                           "partitioned": False}
    for attr in parts[1:]:
        key, _, val = attr.partition("=")
        key, val = key.strip().lower(), val.strip()[:120]
        if key == "httponly":
            out["httponly"] = True
        elif key == "secure":
            out["secure"] = True
        elif key == "partitioned":
            out["partitioned"] = True
        elif key == "samesite":
            out["samesite"] = val or ""
        elif key in ("domain", "path", "expires"):
            out[key] = val
        elif key == "max-age":
            out["max_age"] = val
    return out


def select_headers(headers_raw: list[dict[str, Any]] | None) -> tuple[dict[str, str], list[dict[str, Any]]]:
    headers: dict[str, str] = {}
    cookies: list[dict[str, Any]] = []
    for h in headers_raw or []:
        name = str(h.get("name") or "").strip().lower()
        value = str(h.get("value") or "")
        if name == "set-cookie":
            cookies.extend(parse_set_cookie(line) for line in value.split("\n") if line.strip())
            continue
        if name not in SECURITY_HEADERS and not name.startswith("access-control-"):
            continue
        headers[name] = f"{headers[name]}, {value}" if name in headers else value
    return {k: v[:HEADER_VALUE_CHARS] for k, v in headers.items()}, cookies[:MAX_COOKIES]


def navigation_view(res: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(res, dict) or "headers_raw" not in res:
        return res
    out = dict(res)
    headers, cookies = select_headers(out.pop("headers_raw"))
    out["final_url"] = out.get("url")
    out["headers"] = headers
    out["set_cookies"] = cookies
    expected = list(EXPECTED_HEADERS)
    if str(out.get("url") or "").startswith("https://"):
        expected.append("strict-transport-security")
    out["missing_headers"] = [h for h in expected if h not in headers]
    out["redirects"] = list(out.get("redirects") or [])[-MAX_REDIRECTS:]
    return out


def cookie_view(c: dict[str, Any]) -> dict[str, Any]:
    value = str(c.get("value") or "")
    length = c.get("value_length")
    expires = c.get("expires")
    session = expires is None or (isinstance(expires, (int, float)) and expires < 0)
    return {
        "name": str(c.get("name") or "")[:120],
        "domain": c.get("domain"),
        "path": c.get("path"),
        "expires": None if session else int(expires),
        "session": session,
        "httponly": bool(c.get("httpOnly", c.get("httponly", False))),
        "secure": bool(c.get("secure", False)),
        "samesite": c.get("sameSite", c.get("samesite")),
        "value_prefix": value[:COOKIE_VALUE_CHARS],
        "value_length": int(length) if isinstance(length, int) else len(value),
    }


def cookies_view(res: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(res, dict) or not res.get("ok"):
        return res
    jar = [cookie_view(c) for c in (res.get("cookies") or [])[:MAX_COOKIES]]
    return {"ok": True, "url": res.get("url"), "origin": page_origin(str(res.get("url") or "")),
            "count": len(res.get("cookies") or []), "cookies": jar}


def token_reasons(key: str, value: str) -> list[str]:
    reasons = []
    if _TOKEN_NAME.search(key or ""):
        reasons.append("name")
    if _JWT.search(value or ""):
        reasons.append("jwt")
    elif _TOKEN_FIELD.search(value or ""):
        reasons.append("token_field")
    return reasons


def _store_view(store: dict[str, Any] | None) -> tuple[dict[str, Any], int]:
    store = store or {}
    items = []
    for item in store.get("items") or []:
        key = str(item.get("key") or "")
        value = str(item.get("value") or "")
        length = item.get("length")
        length = int(length) if isinstance(length, int) else len(value)
        row: dict[str, Any] = {"key": key[:200], "value": value[:STORAGE_VALUE_CHARS], "length": length,
                               "truncated": length > STORAGE_VALUE_CHARS}
        reasons = token_reasons(key, value)
        if reasons:
            row["looks_sensitive"] = reasons
        items.append(row)
    items.sort(key=lambda row: "looks_sensitive" not in row)
    kept, cut = items[:MAX_STORAGE_ITEMS], items[MAX_STORAGE_ITEMS:]
    out: dict[str, Any] = {"count": int(store.get("count") or len(items)), "items": kept}
    if out["count"] > len(kept):
        out["omitted"] = out["count"] - len(kept)
    if store.get("error"):
        out["error"] = str(store["error"])[:200]
    return out, sum("looks_sensitive" in row for row in cut)


def _fit_storage(out: dict[str, Any], limit: int) -> dict[str, Any]:
    views = (("localStorage", out["local_storage"]), ("sessionStorage", out["session_storage"]))
    while len(json.dumps(out)) > limit:
        filled = [pair for pair in views if pair[1]["items"]]
        if not filled:
            break
        label, view = max(filled, key=lambda p: ("looks_sensitive" not in p[1]["items"][-1],
                                                 len(json.dumps(p[1]["items"]))))
        row = view["items"].pop()
        view["omitted"] = view.get("omitted", 0) + 1
        if row.get("looks_sensitive"):
            out["flagged"].remove(f"{label}:{row['key']}")
            out["flagged_omitted"] = out.get("flagged_omitted", 0) + 1
    return out


def storage_view(res: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(res, dict) or not res.get("ok"):
        return res
    (local, local_cut), (session, session_cut) = _store_view(res.get("local")), _store_view(res.get("session"))
    flagged = [f"{label}:{row['key']}" for label, view in (("localStorage", local), ("sessionStorage", session))
               for row in view["items"] if row.get("looks_sensitive")]
    url = str(res.get("url") or "")
    out = {"ok": True, "url": url[:NETWORK_URL_CHARS], "origin": res.get("origin") or page_origin(url),
           "flagged": flagged, "local_storage": local, "session_storage": session}
    if local_cut or session_cut:
        out["flagged_omitted"] = local_cut + session_cut
    return _fit_storage(out, result_limit("browser_storage"))


def _cap_row(row: dict[str, Any]) -> dict[str, Any]:
    cut = [k for k, v in row.items() if isinstance(v, str) and len(v) > NETWORK_URL_CHARS]
    return {**row, **{k: row[k][:NETWORK_URL_CHARS] for k in cut}, "truncated": cut} if cut else row


def _json_prefix(text: str, budget: int) -> str:
    if len(json.dumps(text)) <= budget:
        return text
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if len(json.dumps(text[:mid])) <= budget:
            low = mid
        else:
            high = mid - 1
    return text[:low]


def read_view(res: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(res, dict) or not res.get("ok"):
        return res
    raw_text = str(res.get("text") or "")
    text = raw_text[:READ_TEXT_CHARS]
    out: dict[str, Any] = {
        "ok": True,
        "url": str(res.get("url") or "")[:READ_PAGE_URL_CHARS],
        "title": str(res.get("title") or "")[:NETWORK_URL_CHARS],
        "links": [r for r in res.get("links") or [] if isinstance(r, dict)],
        "inputs": [r for r in res.get("inputs") or [] if isinstance(r, dict)],
        "text": "",
        "captured_text_length": len(raw_text),
        "text_truncated": False,
    }
    reserved = min(len(json.dumps(text)), READ_TEXT_MIN_CHARS)
    if len(json.dumps(out)) + reserved > READ_RESULT_CHARS:
        out["links"] = [_cap_row(r) for r in out["links"]]
        out["inputs"] = [_cap_row(r) for r in out["inputs"]]
    while len(json.dumps(out)) + reserved > READ_RESULT_CHARS and (out["links"] or out["inputs"]):
        longest = max(("links", "inputs"), key=lambda k: len(json.dumps(out[k])))
        out[longest].pop()
        out[f"{longest}_truncated"] = True
    out["text"] = _json_prefix(text, READ_RESULT_CHARS - len(json.dumps(out)) + len(json.dumps("")))
    out["text_truncated"] = len(raw_text) > len(out["text"])
    return out


def eval_view(res: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(res, dict) or not res.get("ok"):
        return res
    text = str(res.get("result") if res.get("result") is not None else "")
    length = res.get("length")
    length = int(length) if isinstance(length, int) else len(text)
    return {"ok": True, "url": res.get("url"), "type": res.get("type"), "result": text[:EVAL_RESULT_CHARS],
            "length": length, "truncated": length > EVAL_RESULT_CHARS}


def _status_int(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def network_view(res: dict[str, Any], method: str | None = None, url_contains: str | None = None,
                 status_min: int | None = None, only_xhr: bool = False) -> dict[str, Any]:
    if not isinstance(res, dict) or not res.get("ok"):
        return res
    entries = [e for e in (res.get("entries") or []) if isinstance(e, dict)]
    want_method = (method or "").strip().upper()
    needle = (url_contains or "").strip().lower()
    matched = []
    for e in entries:
        if want_method and str(e.get("method") or "").upper() != want_method:
            continue
        if needle and needle not in str(e.get("url") or "").lower():
            continue
        status = _status_int(e.get("status"))
        if status_min is not None and (status is None or status < status_min):
            continue
        if only_xhr and str(e.get("resource_type") or "") not in XHR_TYPES:
            continue
        matched.append(e)
    rows = [{
        "method": e.get("method"),
        "url": str(e.get("url") or "")[:NETWORK_URL_CHARS],
        "status": _status_int(e.get("status")),
        "resource_type": e.get("resource_type"),
        **({"request_content_type": e["request_content_type"]} if e.get("request_content_type") else {}),
        "has_body": bool(e.get("has_body")),
        "response_content_type": e.get("response_content_type") or "",
        "size": e.get("size"),
        **({"error": e["error"]} if e.get("error") else {}),
    } for e in matched[-NETWORK_MAX_ENTRIES:]]
    dropped = len(matched) - len(rows)
    while rows and len(json.dumps(rows)) > NETWORK_RESULT_CHARS:
        rows.pop(0)
        dropped += 1
    return {"ok": True, "page_url": res.get("page_url"), "capturing": bool(res.get("capturing", True)),
            "captured": len(entries), "matched": len(matched), "returned": len(rows),
            "omitted_oldest": dropped, "entries": rows}


def _clean_exclusions(exclusions: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in exclusions or []:
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


NO_EXCLUSION_SUPPORT = ("the browser helper in this Kali image does not support exclusions; "
                        "pull the latest redcell-kali image")


def exclusion_error(error: Any) -> str:
    """Why handing the exclusions to the browser helper failed. An image from before the exclusions action
    connects to the browser first, so it can also fail on that connection."""
    text = str(error or "")
    if text.startswith("unknown action") or "connect_over_cdp" in text:
        return NO_EXCLUSION_SUPPORT
    return text or "failed to apply browser exclusions"


class BrowserManager:
    def __init__(
        self,
        backend: Any,
        session_id: str,
        bus: Any = None,
        exclusions: list[str] | None = None,
    ) -> None:
        self.backend = backend
        self.session_id = session_id
        self.bus = bus
        self.owner = "agent"
        self._started = False
        self._exclusions: list[str] = _clean_exclusions(exclusions)
        self._synced_exclusions: list[str] | None = None
        self._exclusion_lock = asyncio.Lock()

    def set_owner(self, owner: str) -> None:
        self.owner = "operator" if owner == "operator" else "agent"

    async def sync_exclusions(self, exclusions: list[str] | None, *, force: bool = False) -> dict[str, Any] | None:
        clean = _clean_exclusions(exclusions)
        async with self._exclusion_lock:
            self._exclusions = clean
            if not force and self._synced_exclusions == clean:
                return None
            if not force and self._synced_exclusions is None and not clean and not self._started:
                return None
            cmd = "rc-browser exclusions " + shlex.quote(json.dumps(clean))
            res = await self.backend.run(cmd)
            out = _parse_json(getattr(res, "output", res))
            if out.get("ok"):
                self._synced_exclusions = list(clean)
                return out
            self._synced_exclusions = None
            return {**out, "ok": False, "error": exclusion_error(out.get("error"))}

    async def ensure_started(self) -> None:
        if self._exclusions and self._synced_exclusions != self._exclusions:
            sync = await self.sync_exclusions(self._exclusions)
            if sync is not None and not sync.get("ok"):
                raise RuntimeError(str(sync.get("error") or "failed to apply browser exclusions"))
        if self._started:
            return
        if self._synced_exclusions is None:
            await self.sync_exclusions(self._exclusions, force=True)
        res = await self.backend.run("rc-browserd start")
        if getattr(res, "exit_code", 0):
            raise RuntimeError(f"the browser did not start: {str(getattr(res, 'output', '')).strip()[-200:]}")
        self._started = True
        if self._synced_exclusions is None and not self._exclusions:
            self._synced_exclusions = []

    async def stop(self) -> None:
        if not self._started:
            return
        try:
            await self.backend.run("rc-browserd stop")
        finally:
            self._started = False
            self._synced_exclusions = None

    async def _run_helper(self, *parts: str, timeout: float | None = None) -> dict[str, Any]:
        cmd = "rc-browser " + " ".join(shlex.quote(p) for p in parts)
        if timeout is None:
            res = await self.backend.run(cmd)
        else:
            try:
                res = await asyncio.wait_for(self.backend.run(cmd), timeout)
            except TimeoutError:
                return {"ok": False, "error": f"browser {parts[0]} did not finish within {int(timeout)}s"}
        out = _parse_json(getattr(res, "output", res))
        if str(out.get("error") or "").startswith("unknown action"):
            out["error"] = (f"the browser helper in this Kali image does not support {parts[0]}; "
                            "pull the latest redcell-kali image")
        return out

    async def _action(self, *parts: str, timeout: float | None = None) -> dict[str, Any]:
        if self.owner == "operator":
            return {"status": "operator_has_control"}
        if self._exclusions and self._synced_exclusions != self._exclusions:
            sync = await self.sync_exclusions(self._exclusions)
            if sync is not None and not sync.get("ok"):
                return sync
        try:
            await self.ensure_started()
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}
        out = await self._run_helper(*parts, timeout=timeout)
        error = str(out.get("error") or "")
        if "exclusion list could not be read" in error:
            sync = await self.sync_exclusions(self._exclusions, force=True)
            if sync is not None and not sync.get("ok"):
                return sync
            out = await self._run_helper(*parts, timeout=timeout)
        elif "browser exclusion guard is not running" in error:
            await self.backend.run("rc-browserd start")
            out = await self._run_helper(*parts, timeout=timeout)
        return out

    async def open(self, url: str) -> dict[str, Any]:
        return navigation_view(await self._action("open", url))

    async def click(self, selector: str) -> dict[str, Any]:
        return navigation_view(await self._action("click", selector))

    async def type(self, selector: str, text: str, submit: bool = False) -> dict[str, Any]:
        parts = ["type", selector, text]
        if submit:
            parts.append("--submit")
        return navigation_view(await self._action(*parts))

    async def read(self) -> dict[str, Any]:
        return read_view(await self._action("read"))

    async def screenshot(self) -> dict[str, Any]:
        return await self._action("screenshot")

    async def location(self) -> dict[str, Any]:
        return await self._action("location")

    async def cookies(self) -> dict[str, Any]:
        return cookies_view(await self._action("cookies"))

    async def storage(self) -> dict[str, Any]:
        return storage_view(await self._action("storage"))

    async def evaluate(self, expression: str, origin: str) -> dict[str, Any]:
        return eval_view(await self._action("eval", expression, origin, timeout=EVAL_WALL_SECONDS))

    async def network(self, method: str | None = None, url_contains: str | None = None,
                      status_min: int | None = None, only_xhr: bool = False) -> dict[str, Any]:
        out = network_view(await self._action("network"), method=method, url_contains=url_contains,
                           status_min=status_min, only_xhr=only_xhr)
        if out.get("ok") and not out.get("capturing"):
            await self.backend.run("rc-browserd start")
            out["note"] = ("network capture was not running and has been restarted; it records requests "
                           "from now on")
        return out


def _parse_json(output: Any) -> dict[str, Any]:
    """rc-browser prints one JSON line. Scan from the last non-empty line so any
    startup log noise ahead of it is ignored."""
    text = output if isinstance(output, str) else str(output)
    for line in reversed([ln for ln in text.splitlines() if ln.strip()]):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return {"ok": False, "error": "no JSON from rc-browser", "raw": text[:300]}
