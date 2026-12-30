"""Changes a run makes on its targets: tracking them, and removing them when the run ends."""

from __future__ import annotations

import asyncio
import posixpath
import re
import shlex
from typing import Any
from urllib.parse import urlparse

from ...db import session_scope
from ...logs import get_logger
from ...repositories import target_artifacts as artifacts_repo
from .. import scope
from .recording import http_requests

CLEANUP_TIMEOUT = 90.0
MAX_CLEANUP = 30
LISTED = 15
_GONE_CODES = (404, 410)
_EXEC_FILE = re.compile(r"@['\"]?([^\s'\";,]+\." + scope._EXEC_EXT + r")\b", re.I)
_EXEC_URL = re.compile(r"\." + scope._EXEC_EXT + r"$", re.I)
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_log = get_logger("engine.artifacts")


def upload_artifacts(command: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for req in http_requests(command):
        url = req["url"]
        try:
            parsed = urlparse(url)
        except ValueError:
            continue
        host = (parsed.hostname or "").lower()
        if not host or host in _LOOPBACK or host.startswith("127."):
            continue
        body = req.get("body") or ""
        match = _EXEC_FILE.search(body)
        if match:
            name = posixpath.basename(match.group(1))
            found.append({"kind": "file", "host": host, "location": f"{name} uploaded to {url}",
                          "description": (f"{name} was uploaded to {url} with curl. REDCELL does not know where "
                                          "the target stored it.")})
        elif req["method"] == "PUT" and _EXEC_URL.search(parsed.path or ""):
            found.append({"kind": "file", "host": host, "location": url, "check_url": url,
                          "cleanup": f"curl -s -X DELETE {shlex.quote(url)}",
                          "description": f"{posixpath.basename(parsed.path)} was written to {url} with an HTTP PUT."})
    return found


def _host_of(value: str) -> str:
    text = (value or "").strip()
    if "://" in text:
        try:
            return (urlparse(text).hostname or "").lower()
        except ValueError:
            return ""
    return ""


def _line(row) -> str:
    where = f" on {row.host}" if row.host and row.host not in row.location else ""
    return f"{row.kind} {row.location}{where}"


def cleanup_message(removed: list, left: list) -> str | None:
    if not removed and not left:
        return None
    lines: list[str] = []
    if removed:
        lines.append(f"Target cleanup: removed {len(removed)} item(s) this engagement placed on the target.")
        lines += [f"- {_line(r)}" for r in removed[:LISTED]]
    if left:
        if lines:
            lines.append("")
        lines.append(f"Still on the target ({len(left)}). Remove these by hand, they were put there by "
                     "this engagement:")
        for r in left[:LISTED]:
            why = f" ({r.note})" if r.note else ""
            lines.append(f"- {_line(r)}{why}")
        if len(left) > LISTED:
            lines.append(f"({len(left) - LISTED} more in the report)")
    return "\n".join(lines)


OUTSTANDING = ("Changes earlier REDCELL runs made on the target that are still there. They were put there by "
               "this engagement, so do not report them as findings. If you can, remove them and mark them removed "
               "with record_target_artifact:")


def outstanding_line(r) -> str:
    return f"- {r.id} {_line(r)}: {r.description}" if r.description else f"- {r.id} {_line(r)}"


def outstanding_note(rows: list) -> str | None:
    return "\n".join([OUTSTANDING, *(outstanding_line(r) for r in rows[:LISTED])]) if rows else None


class TargetArtifactsMixin:
    async def _record_target_artifact(self, args: dict[str, Any], source: str = "agent") -> dict[str, Any]:
        aid = str(args.get("id") or "").strip()
        status = str(args.get("status") or artifacts_repo.PRESENT).strip().lower()
        if status not in (artifacts_repo.PRESENT, artifacts_repo.REMOVED):
            return {"error": "status must be present or removed"}
        async with session_scope() as s:
            if aid:
                row = await artifacts_repo.get(s, self.session_id, aid)
                if row is None:
                    return {"error": f"no tracked target change {aid} in this session"}
                self._update_artifact(row, args)
                if status == artifacts_repo.REMOVED:
                    await artifacts_repo.set_status(s, row, artifacts_repo.REMOVED, "removed by the agent")
                await s.flush()
                result = {"id": row.id, "status": row.status}
            else:
                location = str(args.get("location") or "").strip()
                if not location:
                    return {"error": "location is required: the path, URL or account name on the target"}
                host = (str(args.get("host") or "").strip().lower() or _host_of(location)
                        or _host_of(str(args.get("check_url") or "")))
                row = await artifacts_repo.find_open(s, self.session_id, host, location)
                if row is None:
                    kind = str(args.get("kind") or "file").strip().lower()
                    row = await artifacts_repo.create(s, {
                        "session_id": self.session_id, "run_id": self.run_id,
                        "kind": kind if kind in artifacts_repo.KINDS else "other",
                        "host": host, "location": location[:500],
                        "description": str(args.get("description") or "")[:2000],
                        "source": source, "status": artifacts_repo.PRESENT,
                    })
                self._update_artifact(row, args)
                if status == artifacts_repo.REMOVED:
                    await artifacts_repo.set_status(s, row, artifacts_repo.REMOVED, "removed by the agent")
                await s.flush()
                result = {"id": row.id, "status": row.status}
            label = _line(row)
        await self._event("orchestrator", "steer", f"target change {result['status']}: {label}")
        if result["status"] == artifacts_repo.PRESENT:
            result["note"] = ("Tracked. When you remove it, call record_target_artifact with this id and status "
                              "removed. Anything still present when the run ends is removed with its cleanup "
                              "command, or listed for the operator.")
        return result

    @staticmethod
    def _update_artifact(row, args: dict[str, Any]) -> None:
        cleanup = str(args.get("cleanup") or "").strip()
        if cleanup:
            row.cleanup = cleanup[:2000]
        check = str(args.get("check_url") or "").strip()
        if check:
            row.check_url = check[:1000]
        description = str(args.get("description") or "").strip()
        if description and not row.description:
            row.description = description[:2000]

    async def _track_uploads(self, command: str, agent: str) -> None:
        try:
            items = upload_artifacts(command)
            exclusions = getattr(self, "exclusions", None) or []
            for item in items:
                if (self.scope or exclusions) and not scope.in_scope(item["host"], self.scope, exclusions):
                    continue
                async with session_scope() as s:
                    if await artifacts_repo.find_open(s, self.session_id, item["host"], item["location"]):
                        continue
                    await artifacts_repo.create(s, {"session_id": self.session_id, "run_id": self.run_id,
                                                    "source": "auto", "status": artifacts_repo.PRESENT, **item})
                await self._event(agent, "steer", f"target change tracked: file {item['location']}")
        except Exception:
            _log.warning("could not track an upload for run %s", self.run_id, exc_info=True)

    async def _cleanup_target(self) -> None:
        if getattr(self, "_target_cleaned", False) or not getattr(self, "_target_ready", False):
            return
        self._target_cleaned = True
        try:
            async with session_scope() as s:
                rows = await artifacts_repo.outstanding(s, self.session_id)
            if not rows:
                return
            if any(not t.done() for t in self._executor_tasks):
                await self._wind_down_executors()
            await self._event("orchestrator", "steer", f"cleaning up {len(rows)} change(s) on the target")
            removed, left = [], []
            for i, row in enumerate(rows):
                if i >= MAX_CLEANUP:
                    status, note = artifacts_repo.LEFT, "not attempted, too many items to clean up in one run"
                else:
                    status, note = await self._remove_artifact(row)
                async with session_scope() as s:
                    fresh = await artifacts_repo.get(s, self.session_id, row.id)
                    if fresh is None:
                        continue
                    await artifacts_repo.set_status(s, fresh, status, note)
                    (removed if status == artifacts_repo.REMOVED else left).append(fresh)
                await self._event("orchestrator", "steer", f"cleanup {status}: {_line(row)} ({note})")
            message = cleanup_message(removed, left)
            if message:
                await self._message_operator(message)
        except Exception:
            _log.warning("target cleanup failed for run %s", self.run_id, exc_info=True)

    async def _remove_artifact(self, row) -> tuple[str, str]:
        if not row.cleanup:
            if row.check_url:
                code = await self._http_status(row.check_url)
                if code in _GONE_CODES:
                    return artifacts_repo.REMOVED, f"no longer there, {row.check_url} returns HTTP {code}"
                if code:
                    return artifacts_repo.LEFT, (f"no cleanup command was recorded, and {row.check_url} "
                                                 f"returns HTTP {code}, which does not show it is gone")
            return artifacts_repo.LEFT, row.note or "no cleanup command was recorded"
        if scope.is_destructive(row.cleanup):
            return artifacts_repo.LEFT, "the cleanup command was refused by the destructive-command guard"
        try:
            if await self._command_scope_block(row.cleanup):
                return artifacts_repo.LEFT, "the cleanup command reaches outside the engagement scope"
            res = await asyncio.wait_for(self._exec(row.cleanup), CLEANUP_TIMEOUT)
        except Exception as exc:
            return artifacts_repo.LEFT, f"cleanup failed: {str(exc)[:160] or type(exc).__name__}"
        if row.check_url:
            code = await self._http_status(row.check_url)
            if code in _GONE_CODES:
                return artifacts_repo.REMOVED, f"cleanup ran, {row.check_url} now returns HTTP {code}"
            if 200 <= code < 300:
                return artifacts_repo.LEFT, f"cleanup ran but {row.check_url} still returns HTTP {code}"
            if code:
                return artifacts_repo.LEFT, (f"cleanup ran, removal not confirmed: {row.check_url} returns "
                                             f"HTTP {code}, which does not show it is gone")
            if res.exit_code == 0:
                return artifacts_repo.LEFT, f"cleanup ran, removal not confirmed: {row.check_url} did not answer"
        if res.exit_code == 0:
            return artifacts_repo.REMOVED, "cleanup command exited 0 (not verified)"
        return artifacts_repo.LEFT, f"cleanup command exited {res.exit_code}"

    async def _http_status(self, url: str) -> int:
        if scope.is_excluded(url, await self._current_exclusions()):
            return 0
        cmd = f"curl -sk -o /dev/null -w '%{{http_code}}' --max-time 15 {shlex.quote(url)}"
        try:
            res = await asyncio.wait_for(self._exec(cmd), 30.0)
        except Exception:
            return 0
        digits = re.findall(r"\d{3}", res.output or "")
        return int(digits[-1]) if digits else 0
