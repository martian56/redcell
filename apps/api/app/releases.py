"""Release information for martian56/redcell from the GitHub API, cached in process."""

from __future__ import annotations

import datetime as dt
import re
import time
from dataclasses import dataclass, field
from typing import Any

REPO = "martian56/redcell"
API = "https://api.github.com"
TTL = 600.0
COMPARE_TTL = 3600.0
ERROR_RETRY = 60.0
MAX_BODY = 20_000
MIGRATIONS_DIR = "packages/core/redcell_core/alembic/versions/"
_HEADERS = {
    "accept": "application/vnd.github+json",
    "x-github-api-version": "2022-11-28",
    "user-agent": "redcell-updates",
}
_IMAGE_ROW = re.compile(r"^\|\s*([A-Za-z]+)\s*\|[^|]*\|\s*[vV]?([0-9][0-9A-Za-z.\-+]*)\s*\|", re.M)


def norm(v: str | None) -> tuple[int, ...]:
    if not v:
        return ()
    parts: list[int] = []
    for p in v.strip().lstrip("vV").split("-")[0].split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def bare(v: str | None) -> str:
    return (v or "").strip().lstrip("vV")


def image_versions_from_notes(body: str | None) -> dict[str, str]:
    versions: dict[str, str] = {}
    for m in _IMAGE_ROW.finditer(body or ""):
        versions.setdefault(m.group(1).lower(), m.group(2))
    return versions


@dataclass
class Release:
    tag: str
    version: str
    name: str
    published_at: str | None
    body: str
    url: str
    kali_version: str | None
    mobile_version: str | None


@dataclass
class ReleaseCache:
    releases: list[Release] = field(default_factory=list)
    fetched: bool = False
    at: float = 0.0
    checked_at: str | None = None
    etag: str | None = None
    error: str | None = None
    retry_after: float = 0.0
    compare: dict[tuple[str, str], tuple[float, dict]] = field(default_factory=dict)


cache = ReleaseCache()


def reset() -> None:
    global cache
    cache = ReleaseCache()


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def _parse(items: list[dict[str, Any]]) -> list[Release]:
    out: list[Release] = []
    for it in items:
        if not isinstance(it, dict) or it.get("draft") or it.get("prerelease"):
            continue
        tag = str(it.get("tag_name") or "")
        if not tag or not norm(tag):
            continue
        body = str(it.get("body") or "")[:MAX_BODY]
        images = image_versions_from_notes(body)
        out.append(Release(
            tag=tag,
            version=bare(tag),
            name=str(it.get("name") or tag),
            published_at=it.get("published_at"),
            body=body,
            url=str(it.get("html_url") or f"https://github.com/{REPO}/releases/tag/{tag}"),
            kali_version=images.get("kali"),
            mobile_version=images.get("mobile"),
        ))
    out.sort(key=lambda r: norm(r.tag), reverse=True)
    return out


def _rate_limit_reset(r: Any) -> float | None:
    if r.status_code == 429 or (r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0"):
        reset_at = r.headers.get("x-ratelimit-reset")
        retry = r.headers.get("retry-after")
        if retry and retry.isdigit():
            return time.time() + int(retry)
        if reset_at and reset_at.isdigit():
            return float(reset_at)
        return time.time() + 60
    return None


def _when(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.UTC).strftime("%H:%M UTC")


async def _get(client: Any, url: str, headers: dict[str, str]) -> Any:
    return await client.get(url, headers=headers)


def _client() -> Any:
    import httpx

    return httpx.AsyncClient(timeout=8.0, follow_redirects=True)


async def refresh(force: bool = False) -> ReleaseCache:
    now = time.time()
    if not force and cache.at and now - cache.at < TTL:
        return cache
    if now < cache.retry_after:
        cache.error = f"GitHub's rate limit was reached. Try again after {_when(cache.retry_after)}."
        return cache
    headers = dict(_HEADERS)
    if cache.etag and cache.fetched:
        headers["if-none-match"] = cache.etag
    try:
        async with _client() as client:
            r = await _get(client, f"{API}/repos/{REPO}/releases?per_page=100", headers)
    except Exception as exc:
        cache.at = now - TTL + ERROR_RETRY
        cache.error = f"Could not reach GitHub ({type(exc).__name__}). Check this server's internet access."
        return cache
    cache.at = now
    cache.checked_at = _now_iso()
    limited = _rate_limit_reset(r)
    if limited is not None:
        cache.retry_after = limited
        cache.error = f"GitHub's rate limit was reached. Try again after {_when(limited)}."
        return cache
    if r.status_code == 304:
        cache.error = None
        return cache
    if r.status_code != 200:
        cache.at = now - TTL + ERROR_RETRY
        cache.error = f"GitHub answered with status {r.status_code}."
        return cache
    try:
        data = r.json()
    except ValueError:
        cache.error = "GitHub sent a response that could not be read."
        return cache
    cache.releases = _parse(data if isinstance(data, list) else [])
    cache.fetched = True
    cache.etag = r.headers.get("etag")
    cache.error = None
    return cache


def latest(c: ReleaseCache | None = None) -> Release | None:
    c = c or cache
    return c.releases[0] if c.releases else None


async def migrations_between(current: str, target: str) -> dict:
    """Whether the code between two tags adds alembic migrations, from GitHub's compare API."""
    if not norm(current) or not norm(target) or current == "dev":
        return {"known": False, "count": 0, "reason": "the installed version is not a release build"}
    key = (bare(current), bare(target))
    hit = cache.compare.get(key)
    if hit and time.time() - hit[0] < COMPARE_TTL:
        return hit[1]
    if time.time() < cache.retry_after:
        return {"known": False, "count": 0, "reason": "GitHub's rate limit was reached"}
    url = f"{API}/repos/{REPO}/compare/v{key[0]}...v{key[1]}"
    try:
        async with _client() as client:
            r = await _get(client, url, dict(_HEADERS))
    except Exception:
        return {"known": False, "count": 0, "reason": "GitHub could not be reached"}
    limited = _rate_limit_reset(r)
    if limited is not None:
        cache.retry_after = limited
        return {"known": False, "count": 0, "reason": "GitHub's rate limit was reached"}
    if r.status_code != 200:
        return {"known": False, "count": 0, "reason": f"GitHub could not compare the two versions ({r.status_code})"}
    try:
        files = r.json().get("files")
    except (ValueError, AttributeError):
        files = None
    if not isinstance(files, list):
        return {"known": False, "count": 0, "reason": "GitHub sent a comparison that could not be read"}
    added = [f for f in files if isinstance(f, dict)
             and str(f.get("filename", "")).startswith(MIGRATIONS_DIR)
             and str(f.get("filename", "")).endswith(".py")
             and f.get("status") in ("added", "renamed", "copied")]
    if added:
        result = {"known": True, "count": len(added), "reason": ""}
    elif len(files) >= 300:
        result = {"known": False, "count": 0, "reason": "the change is too large for GitHub to list every file"}
    else:
        result = {"known": True, "count": 0, "reason": ""}
    cache.compare[key] = (time.time(), result)
    return result
