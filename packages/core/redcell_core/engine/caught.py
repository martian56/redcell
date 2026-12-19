"""Process-local record of reverse shells caught per session, so the executor
whose delivery triggered a callback can be told the new shell's id right after
the tool call that caught it. The listener manager and the remote-listener
bridge record here when a shell lands; the run drains it per executor turn."""

from __future__ import annotations

from collections import defaultdict

_MAX_PER_SESSION = 100
_caught: dict[str, list[dict[str, str]]] = defaultdict(list)


def record(session_id: str, shell_id: str, remote: str) -> None:
    bucket = _caught[session_id]
    bucket.append({"id": shell_id, "remote": remote or "unknown"})
    if len(bucket) > _MAX_PER_SESSION:
        del bucket[:-_MAX_PER_SESSION]


def recent(session_id: str) -> list[dict[str, str]]:
    return list(_caught.get(session_id, ()))


def clear(session_id: str) -> None:
    _caught.pop(session_id, None)
