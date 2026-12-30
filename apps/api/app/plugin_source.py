"""Download a plugin archive from GitHub, pinned to a commit."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from redcell_core.config import settings
from redcell_core.logs import get_logger
from redcell_core.skills.plugins import MAX_ARCHIVE_BYTES

from .releases import _rate_limit_reset, _when

GIT = "https://github.com"
API = "https://api.github.com"
ARCHIVE = "https://codeload.github.com"
TIMEOUT = 60.0
REFS_TIMEOUT = 15.0
MAX_API_BYTES = 64 * 1024
MAX_REFS_BYTES = 16 * 1024 * 1024
COMMIT_TTL = 120.0
MAX_CACHED_COMMITS = 256
_HEADERS = {"user-agent": "redcell-plugins", "accept-encoding": "identity"}
_OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
_REPO = r"[A-Za-z0-9._-]{1,100}"
_SHORT = re.compile(rf"^({_OWNER})/({_REPO})(?:@(.+))?$")
_URL = re.compile(rf"^(?:https://)?(?:www\.)?github\.com/({_OWNER})/({_REPO})(?:/tree/(.+?))?/?$")
_REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/+-]{0,199}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_SHORT_COMMIT = re.compile(r"^[0-9a-fA-F]{7,40}$")
_REF_LINE = re.compile(rb"^([0-9a-f]{40}) ([^\x00\n]+)(?:\x00[^\n]*)?\n?$")
_MISSING = ("GitHub has no public repository, branch, tag or commit with that name. "
            "Upload a zip for a private one.")

log = get_logger("plugins")
_commits: dict[tuple[str, str, str], tuple[str, float]] = {}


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


async def _get(url: str, headers: dict[str, str], cap: int, *, timeout: float = TIMEOUT,
               missing: tuple[int, ...] = (404, 422), feed: Callable[[bytes], bool] | None = None) -> bytes:
    """GET a fixed GitHub address, refusing redirects and stopping once `cap` bytes are passed.

    With `feed`, each chunk goes to it instead of being kept, and a true answer ends the download.
    """
    import httpx

    try:
        async with asyncio.timeout(timeout), _client() as client, client.stream("GET", url, headers=headers) as r:
            limited = _rate_limit_reset(r)
            if limited is not None:
                raise SourceError(f"GitHub's rate limit was reached. Try again after {_when(limited)}.", 503)
            if r.is_redirect:
                raise SourceError("This repository has moved. Use its new address.")
            if r.status_code in missing:
                raise SourceError(_MISSING, 404)
            if r.status_code != 200:
                raise SourceError(f"GitHub answered with status {r.status_code}.", 502)
            chunks: list[bytes] = []
            total = 0
            async for chunk in r.aiter_raw():
                total += len(chunk)
                if total > cap:
                    raise SourceError(f"The download is larger than {cap // (1024 * 1024)} MB.", 413)
                if feed is None:
                    chunks.append(chunk)
                elif feed(chunk):
                    break
            return b"".join(chunks)
    except TimeoutError as exc:
        raise SourceError("The download from GitHub took too long. Try again.", 504) from exc
    except httpx.HTTPError as exc:
        raise SourceError(f"Could not reach GitHub ({type(exc).__name__}). "
                          "Check this server's internet access.", 502) from exc


class RefReader:
    """Reads git's list of refs as it arrives and stops as soon as the wanted one is known."""

    def __init__(self, ref: str | None) -> None:
        self.ref = ref
        self.found: dict[bytes, str] = {}
        self.finished = False
        self._buffer = b""
        self._started = False
        self._flushes = 0
        names = ("HEAD",) if ref is None else (f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}")
        if ref is not None and ref.startswith(("heads/", "tags/")):
            names += (f"refs/{ref}^{{}}", f"refs/{ref}")
        self._wanted = [name.encode() for name in names]

    @property
    def commit(self) -> str | None:
        return next((self.found[name] for name in self._wanted if name in self.found), None)

    def feed(self, chunk: bytes) -> bool:
        self._buffer += chunk
        at = 0
        while not self.finished and len(self._buffer) - at >= 4:
            head = self._buffer[at:at + 4]
            if not re.fullmatch(rb"[0-9a-f]{4}", head):
                raise SourceError("GitHub sent a list of branches that could not be read.", 502)
            size = int(head, 16)
            if size == 0:
                self._flushes += 1
                self.finished = self._flushes == 2
                at += 4
                continue
            if size < 5:
                raise SourceError("GitHub sent a list of branches that could not be read.", 502)
            if len(self._buffer) - at < size:
                break
            self._line(self._buffer[at + 4:at + size])
            at += size
            if self._wanted[0] in self.found:
                self.finished = True
        self._buffer = self._buffer[at:]
        return self.finished

    def _line(self, line: bytes) -> None:
        if not self._started:
            if line.rstrip(b"\n") != b"# service=git-upload-pack":
                raise SourceError("GitHub sent a list of branches that could not be read.", 502)
            self._started = True
            return
        match = _REF_LINE.match(line)
        if match is None or self._flushes != 1:
            raise SourceError("GitHub sent a list of branches that could not be read.", 502)
        if match.group(2) in self._wanted:
            self.found[match.group(2)] = match.group(1).decode()


async def _commit_from_git(source: PluginSource) -> str | None:
    """The commit of a branch or tag from git's own list of refs, or None when it is not in it."""
    reader = RefReader(source.ref)
    await _get(f"{GIT}/{source.owner}/{source.repo}.git/info/refs?service=git-upload-pack", dict(_HEADERS),
               MAX_REFS_BYTES, timeout=REFS_TIMEOUT, missing=(401, 404), feed=reader.feed)
    if not reader.finished:
        raise SourceError("GitHub sent an incomplete list of branches.", 502)
    return reader.commit


async def _commit_from_api(source: PluginSource) -> str:
    ref = quote(source.ref or "HEAD", safe="")
    headers = {**_HEADERS, "accept": "application/vnd.github.sha", "x-github-api-version": "2022-11-28"}
    token = settings.github_token.get_secret_value().strip()
    if token.isascii() and token.isprintable() and token:
        headers["authorization"] = f"Bearer {token}"
    raw = await _get(f"{API}/repos/{source.owner}/{source.repo}/commits/{ref}", headers, MAX_API_BYTES)
    commit = raw.decode("ascii", errors="replace").strip()
    if not valid_commit(commit):
        raise SourceError("GitHub sent a response that could not be read.", 502)
    return commit


async def _look_up(source: PluginSource) -> str:
    try:
        commit = await _commit_from_git(source)
    except SourceError as exc:
        if exc.status in (404, 422):
            raise
        log.info("looking up %s over git failed, asking the GitHub API: %s", source, exc)
        return await _commit_from_api(source)
    if commit is None and source.ref is not None and not _SHORT_COMMIT.fullmatch(source.ref):
        raise SourceError(_MISSING, 404)
    return commit or await _commit_from_api(source)


async def resolve_commit(source: PluginSource) -> str:
    """The commit a source points to. Answers are kept for `COMMIT_TTL` seconds."""
    if source.ref is not None and valid_commit(source.ref.lower()):
        return source.ref.lower()
    key = (source.owner.lower(), source.repo.lower(), source.ref or "")
    known = _commits.get(key)
    if known is not None and known[1] > time.monotonic():
        return known[0]
    commit = await _look_up(source)
    _commits.pop(key, None)
    while len(_commits) >= MAX_CACHED_COMMITS:
        del _commits[next(iter(_commits))]
    _commits[key] = (commit, time.monotonic() + COMMIT_TTL)
    return commit


async def download(source: PluginSource, commit: str) -> bytes:
    if not valid_commit(commit):
        raise SourceError("The commit must be a full 40 character hash.")
    return await _get(f"{ARCHIVE}/{source.owner}/{source.repo}/zip/{commit}", dict(_HEADERS), MAX_ARCHIVE_BYTES)
