"""Download a plugin archive from GitHub, pinned to a commit."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from redcell_core.skills.plugins import MAX_ARCHIVE_BYTES

from .releases import _rate_limit_reset, _when

API = "https://api.github.com"
ARCHIVE = "https://codeload.github.com"
TIMEOUT = 60.0
MAX_API_BYTES = 64 * 1024
_HEADERS = {"user-agent": "redcell-plugins", "accept-encoding": "identity"}
_OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
_REPO = r"[A-Za-z0-9._-]{1,100}"
_SHORT = re.compile(rf"^({_OWNER})/({_REPO})(?:@(.+))?$")
_URL = re.compile(rf"^https://github\.com/({_OWNER})/({_REPO})(?:/tree/(.+?))?/?$")
_REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/+-]{0,199}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


class SourceError(Exception):
    """A plugin source that cannot be used, with the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class PluginSource:
    owner: str
    repo: str
    ref: str | None = None

    def __str__(self) -> str:
        base = f"{self.owner}/{self.repo}"
        return f"{base}@{self.ref}" if self.ref else base


def parse_source(text: str) -> PluginSource:
    raw = text.strip()
    match = _SHORT.fullmatch(raw) or _URL.fullmatch(raw)
    if not match:
        raise SourceError("Enter a GitHub repository as owner/repo, owner/repo@ref or its https://github.com address.")
    owner, repo, ref = match.groups()
    repo = repo.removesuffix(".git")
    if repo in ("", ".", ".."):
        raise SourceError("That repository name is not valid.")
    if ref is not None and (not _REF.fullmatch(ref) or ".." in ref or "//" in ref or ref.endswith("/")):
        raise SourceError("That branch, tag or commit name is not valid.")
    return PluginSource(owner, repo, ref)


def valid_commit(commit: str) -> bool:
    return bool(_COMMIT.fullmatch(commit))


def _client() -> Any:
    import httpx

    return httpx.AsyncClient(timeout=15.0, follow_redirects=False)


async def _get(url: str, headers: dict[str, str], cap: int) -> bytes:
    """GET a fixed GitHub address, refusing redirects and stopping once `cap` bytes are passed."""
    import httpx

    try:
        async with asyncio.timeout(TIMEOUT), _client() as client, client.stream("GET", url, headers=headers) as r:
            limited = _rate_limit_reset(r)
            if limited is not None:
                raise SourceError(f"GitHub's rate limit was reached. Try again after {_when(limited)}.", 503)
            if r.is_redirect:
                raise SourceError("This repository has moved. Use its new address.")
            if r.status_code in (404, 422):
                raise SourceError("GitHub has no public repository, branch, tag or commit with that name. "
                                  "Upload a zip for a private one.", 404)
            if r.status_code != 200:
                raise SourceError(f"GitHub answered with status {r.status_code}.", 502)
            chunks: list[bytes] = []
            total = 0
            async for chunk in r.aiter_raw():
                total += len(chunk)
                if total > cap:
                    raise SourceError(f"The download is larger than {cap // (1024 * 1024)} MB.", 413)
                chunks.append(chunk)
            return b"".join(chunks)
    except TimeoutError as exc:
        raise SourceError("The download from GitHub took too long. Try again.", 504) from exc
    except httpx.HTTPError as exc:
        raise SourceError(f"Could not reach GitHub ({type(exc).__name__}). "
                          "Check this server's internet access.", 502) from exc


async def resolve_commit(source: PluginSource) -> str:
    ref = quote(source.ref or "HEAD", safe="")
    raw = await _get(f"{API}/repos/{source.owner}/{source.repo}/commits/{ref}",
                     {**_HEADERS, "accept": "application/vnd.github.sha", "x-github-api-version": "2022-11-28"},
                     MAX_API_BYTES)
    commit = raw.decode("ascii", errors="replace").strip()
    if not valid_commit(commit):
        raise SourceError("GitHub sent a response that could not be read.", 502)
    return commit


async def download(source: PluginSource, commit: str) -> bytes:
    if not valid_commit(commit):
        raise SourceError("The commit must be a full 40 character hash.")
    return await _get(f"{ARCHIVE}/{source.owner}/{source.repo}/zip/{commit}", dict(_HEADERS), MAX_ARCHIVE_BYTES)
