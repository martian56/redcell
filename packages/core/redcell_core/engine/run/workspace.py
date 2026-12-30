"""Workspace preparation: staging files and source into the execution environment, seeding hosts, and saving or restoring artifacts."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from typing import Any

from ... import attachments
from ...config import settings
from ...db import session_scope
from ...logs import get_logger
from ...repositories import files as files_repo
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories.ids import new_id
from ...storage import safe_filename, storage
from .. import scope
from ..host_merge import find_host, split_host
from .support import SourceError, clip_output, hide_url_login
from .support import is_source_url as _is_source_url


class WorkspaceMixin:
    async def _stage_assessment_files(self) -> None:
        for bucket, key, name in self._assessment_meta:
            if not safe_filename(name):
                await self._event("orchestrator", "steer", f"skipped unsafe assessment filename: {name}")
                continue
            try:
                data = await storage.get_bytes(bucket, key)
                await self.backend.stage_file(f"/root/assessment/{name}", data)
            except Exception as exc:
                await self._event("orchestrator", "steer", f"could not stage {name}: {exc}")
                continue
            self.assessment_files.append(name)
            await self._event("orchestrator", "steer", f"staged assessment file: {name}")

    _ARTIFACT_DIR = "/root/artifacts"
    _ARTIFACT_MAX_BYTES = 50 * 1024 * 1024

    async def _stage_artifacts(self) -> None:
        """Restore the session's saved artifacts into the fresh container so an agent
        finds prior work at /root/artifacts/ without having to ask for it."""
        async with session_scope() as s:
            rows = await files_repo.list_for_session(s, self.session_id, kind="artifact")
            meta = [(f.bucket, f.object_key, f.filename) for f in rows]
        staged = 0
        for bucket, key, name in meta:
            if not safe_filename(name):
                continue
            try:
                data = await storage.get_bytes(bucket, key)
                await self.backend.stage_file(f"{self._ARTIFACT_DIR}/{name}", data)
                staged += 1
            except Exception as exc:
                await self._event("orchestrator", "steer", f"could not restore artifact {name}: {exc}")
        if staged:
            await self._event("orchestrator", "steer",
                              f"restored {staged} saved artifact(s) into {self._ARTIFACT_DIR}/")

    async def _save_file(self, args: dict[str, Any]) -> dict[str, Any]:
        path = str(args.get("path", "")).strip()
        if not path:
            return {"saved": False, "error": "path required"}
        name = path.rsplit("/", 1)[-1]
        if not safe_filename(name):
            return {"saved": False, "error": f"unsafe filename: {name}"}
        try:
            data = await self.backend.read_file(path)
        except Exception as exc:
            return {"saved": False, "error": f"could not read {path}: {exc}"}
        if data is None:
            return {"saved": False, "error": f"file not found in container: {path}"}
        if len(data) > self._ARTIFACT_MAX_BYTES:
            return {"saved": False, "error": f"file too large ({len(data)} bytes, max {self._ARTIFACT_MAX_BYTES})"}
        ctype = attachments.content_type_for(name, None, data[:64])
        file_id = new_id("file")
        key = f"artifacts/{self.session_id}/{file_id}/{name}"
        finding_id = str(args.get("findingId") or args.get("finding_id") or "").strip() or None
        same = await self._saved_before(path, name, data, finding_id)
        if same is not None:
            return same
        try:
            await storage.put(settings.bucket_uploads, key, data, ctype)
        except Exception as exc:
            return {"saved": False, "error": f"storage error: {exc}"}
        wanted = name
        async with session_scope() as s:
            if finding_id is not None:
                finding = await findings_repo.get(s, finding_id)
                if finding is None or finding.session_id != self.session_id:
                    finding_id = None
            await files_repo.lock_artifacts(s, self.session_id)
            name = await files_repo.free_artifact_name(s, self.session_id, wanted)
            await files_repo.create(s, {
                "id": file_id, "session_id": self.session_id, "bucket": settings.bucket_uploads,
                "object_key": key, "filename": name, "kind": "artifact",
                "content_type": ctype, "size": len(data), "source": "agent",
                "finding_id": finding_id,
            })
        self._saved_paths()[path] = file_id
        bound = f" (bound to {finding_id})" if finding_id else ""
        await self._event("orchestrator", "net", f"saved file {name} ({len(data)} bytes){bound}")
        out = {"saved": True, "id": file_id, "name": name, "size": len(data), "findingId": finding_id}
        if name != wanted:
            out["note"] = (f"The name {wanted} is already used by another saved file, so this one is called {name}. "
                           "Use that name to load it.")
        return out

    def _saved_paths(self) -> dict[str, str]:
        return self.__dict__.setdefault("_saved_path_ids", {})

    async def _saved_before(self, path: str, name: str, data: bytes, finding_id: str | None) -> dict[str, Any] | None:
        """The answer for a file that was saved from this path before and has not changed since."""
        known = self._saved_paths().get(path)
        async with session_scope() as s:
            row = await files_repo.get(s, known) if known else await files_repo.find_artifact(s, self.session_id, name)
            if row is None or row.session_id != self.session_id or row.size != len(data):
                return None
            if finding_id and row.finding_id not in (None, finding_id):
                return None
            try:
                if await storage.get_bytes(row.bucket, row.object_key) != data:
                    return None
            except Exception:
                return None
            if finding_id and row.finding_id is None:
                finding = await findings_repo.get(s, finding_id)
                if finding is not None and finding.session_id == self.session_id:
                    row.finding_id = finding_id
            return {"saved": True, "id": row.id, "name": row.filename, "size": row.size,
                    "findingId": row.finding_id, "unchanged": True}

    async def _load_file(self, args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name", "")).strip()
        if not name:
            return {"loaded": False, "error": "name required"}
        if not safe_filename(name):
            return {"loaded": False, "error": f"unsafe filename: {name}"}
        dest = str(args.get("dest", "")).strip() or f"{self._ARTIFACT_DIR}/{name}"
        try:
            if await self.backend.file_exists(dest):
                return {"loaded": True, "path": dest, "skipped": True, "reason": "already on disk"}
        except Exception:
            pass
        async with session_scope() as s:
            row = await files_repo.find_artifact(s, self.session_id, name)
            meta = (row.bucket, row.object_key) if row else None
        if meta is None:
            return {"loaded": False, "error": f"no saved artifact named {name} in this session"}
        try:
            data = await storage.get_bytes(*meta)
            await self.backend.stage_file(dest, data)
        except Exception as exc:
            return {"loaded": False, "error": f"could not restore {name}: {exc}"}
        await self._event("orchestrator", "net", f"restored file {name} -> {dest}")
        return {"loaded": True, "path": dest, "size": len(data)}

    _OUTPUT_DIR = "/tmp/redcell-output"

    async def _save_output(self, text: str) -> str | None:
        data = text.encode("utf-8", "replace")
        path = f"{self._OUTPUT_DIR}/{hashlib.sha256(data).hexdigest()[:16]}.txt"
        try:
            if not await self.backend.file_exists(path):
                await self.backend.stage_file(path, data)
                if not await self.backend.file_exists(path):
                    return None
        except Exception:
            get_logger("engine.workspace").warning("could not save long output for run %s", self.run_id,
                                                   exc_info=True)
            return None
        return path

    async def _clip_output(self, text: str, full: str | None = None) -> tuple[str, str]:
        shown, omitted = clip_output(text)
        if not omitted:
            return text, ""
        path = await self._save_output(full or text)
        lead = f"This output was too long to show in full; {omitted} characters were left out of the middle. "
        if path is None:
            return shown, lead + ("The full output could not be saved. If you need the missing part, run it again "
                                  "with a filter such as grep, head or tail.")
        return shown, lead + (f"The full output is saved at {path} in your own execution environment, not on the "
                              "target. Use run_command to grep it or read a slice of it.")

    async def _clip_result(self, result: dict[str, Any]) -> str:
        shown, note = await self._clip_output(json.dumps(result), json.dumps(result, indent=2))
        return self._frame_output(shown, note)

    def _frame_output(self, shown: str, note: str) -> str:
        framed = self._wrap_untrusted(shown)
        return f"{framed}\n[REDCELL] {note}" if note else framed

    async def _prepare_source(self) -> None:
        """For a code-scan run, make the source available at /src in the backend:
        clone a public git repo, or rely on the read-only mount for a local folder.
        Raises SourceError when there is nothing to review."""
        shown = hide_url_login(self.source)
        cloned = _is_source_url(self.source)
        if cloned:
            await self._event("recon", "tool", f"cloning {shown}")
            res = await self._exec(
                f"rm -rf /src && GIT_TERMINAL_PROMPT=0 git clone --depth 1 -- {shlex.quote(self.source)} /src",
                on_output=lambda line: self._event("recon", "tool", hide_url_login(line.rstrip())))
            if res.exit_code != 0:
                lines = [x.strip() for x in hide_url_login(res.output or "").splitlines() if x.strip()]
                raise SourceError(f"The repository {shown} could not be cloned: "
                                  f"{lines[-1][:300] if lines else 'git gave no reason'}. Check the URL, and that "
                                  "the repository can be read without signing in.")
        res = await self._exec("find /src -path /src/.git -prune -o -xtype f -print -quit")
        if res.exit_code != 0 or not (res.output or "").strip():
            if cloned:
                raise SourceError(f"The repository {shown} has no files to review.")
            where = f"on the execution server {self.server.name}" if self.server is not None else "on this host"
            raise SourceError(f"The folder {shown} is empty or does not exist {where}, where the review runs. Use a "
                              "folder that exists there, or a repository URL.")
        await self._event("recon", "steer",
                          "source ready at /src" if cloned else f"reviewing mounted source at /src ({shown})")

    _HOSTNAME_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")

    async def _seed_hosts(self) -> None:
        """Make the engagement's named hosts resolvable in the execution environment.
        Many lab targets are name-based virtual hosts reachable only after an
        /etc/hosts entry (the classic TryHackMe 'add x.thm to /etc/hosts' step). Seed
        it from the session when the host->IP mapping is unambiguous: a single IP
        across scope and targets, mapped to every named host. getent-guarded so it is
        idempotent across a session's runs and never shadows a name that already
        resolves."""
        import ipaddress
        hostnames: list[str] = []
        ips: list[str] = []
        exclusions = getattr(self, "exclusions", None) or []
        for entry in list(self.scope) + list(self.targets):
            if exclusions and scope.is_excluded(entry, exclusions):
                continue
            host = scope.target_host(entry)
            if not host:
                continue
            if host.startswith("*."):
                host = host[2:]
            try:
                ipaddress.ip_address(host)
                if host not in ips:
                    ips.append(host)
                continue
            except ValueError:
                pass
            if host != "localhost" and self._HOSTNAME_RE.match(host) and host not in hostnames:
                hostnames.append(host)
        if len(ips) != 1 or not hostnames:
            return
        ip, hs = ips[0], " ".join(hostnames)
        cmd = (f'for h in {hs}; do getent hosts "$h" >/dev/null 2>&1 || '
               f'echo "{ip} $h" >> /etc/hosts; done')
        try:
            await self._exec(cmd)
            await self._event("orchestrator", "net", f"seeded /etc/hosts: {ip} -> {hs}")
        except Exception as exc:
            await self._event("orchestrator", "steer", f"could not seed /etc/hosts: {exc}")

    async def _seed_targets(self) -> None:
        """Seed the attack surface with the in-scope targets."""
        import urllib.parse
        exclusions = getattr(self, "exclusions", None) or []
        for t in self.targets:
            if exclusions and scope.is_excluded(t, exclusions):
                continue
            host = split_host(urllib.parse.urlparse(t).hostname or t)[0] or t
            try:
                async with session_scope() as s:
                    await hosts_repo.lock_session(s, self.session_id)
                    if find_host(await hosts_repo.list_for_session(s, self.session_id), host, None) is None:
                        await hosts_repo.create(s, {"session_id": self.session_id, "host": host,
                                                    "tech": [], "ports": [], "source": "target"})
            except Exception:
                pass
