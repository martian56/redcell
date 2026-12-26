"""Operator attachments inside a run: read them for the main model, stage them for tools, and
show the operator what was read for them."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from functools import partial
from typing import Any

from ... import attachments as att_mod
from ... import helper_models
from ...bus import chat_channel
from ...config import settings
from ...db import session_scope
from ...models import ChatMessage
from ...repositories import chat as chat_repo
from ...repositories import files as files_repo
from ...repositories import loot as loot_repo
from ...storage import safe_filename, storage
from .. import media

_CACHE_MAX = 6


class OperatorMediaMixin:
    def _main_model(self, client=None) -> tuple[str, str]:
        cfg = getattr(client or self.llm, "cfg", None)
        return (getattr(cfg, "provider", "") or "", getattr(cfg, "model", "") or "")

    async def _media_bytes(self, file_id: str) -> bytes | None:
        cache: dict[str, bytes] = self.__dict__.setdefault("_media_cache", {})
        if file_id in cache:
            return cache[file_id]
        data = await media.load_bytes(file_id)
        if data is not None:
            if len(cache) >= _CACHE_MAX:
                cache.pop(next(iter(cache)))
            cache[file_id] = data
        return data

    async def _hydrate(self, messages: list[dict[str, Any]], client=None) -> list[dict[str, Any]]:
        main = self._main_model(client)
        fallback = main != self._main_model() and settings.run_mode == "live"
        reader = partial(self._read_for_fallback, main) if fallback else None
        return await media.hydrate(messages, main=main, loader=self._media_bytes, reader=reader)

    async def _read_for_fallback(self, main: tuple[str, str], item: dict[str, Any]) -> str:
        """What a helper model reads in a file the fallback `main` cannot take. Read once per run."""
        readings: dict[str, str] = self.__dict__.setdefault("_fallback_readings", {})
        fid, name = str(item.get("fileId") or ""), str(item.get("name") or "file")
        if fid in readings:
            return readings[fid]
        att = {"fileId": fid, "filename": name, "contentType": item.get("mime")}
        prepared = await media.prepare([att], main=main, resolver=partial(self._fallback_helper, main))
        if prepared.cost or prepared.tokens:
            await self._book_usage({"usage_tokens": prepared.tokens, "cost": prepared.cost}, "helper")
        if any(u.get("derivedText") for u in prepared.updates.values()):
            readings[fid] = "\n".join(prepared.lines)
        else:
            readings[fid] = f"[You cannot open {name}, and no other model could read it for you.]"
            await self._operator_notice(f"The fallback model {main[1]} cannot open {name}, and no other model could "
                                        "read it. The run goes on without it.")
        return readings[fid]

    async def _fallback_helper(self, main: tuple[str, str], task: str) -> helper_models.Resolution:
        """The helper for a fallback model. The primary has just failed, so it is not asked to help."""
        primary = self._main_model()
        async with session_scope() as s:
            providers, keyed, choices, _ = await helper_models.context(s)
        choice = choices.get(task) or {}
        if choice.get("main") or (choice.get("provider"), choice.get("model")) == primary:
            choice = {}
        pools = [[replace(p, models=tuple(m for m in p.models if (p.id, m) != primary)) for p in providers]]
        if main[0] != primary[0]:
            pools.insert(0, [p for p in providers if p.id != primary[0]])
        for pool in pools:
            found = await asyncio.to_thread(helper_models.resolve_helper, task, main=main, providers=pool,
                                            keyed=keyed, choice=choice)
            if found.available:
                break
        return replace(found, native=False)

    async def _stage_operator_files(self, atts: list[dict]) -> set[str]:
        staged: set[str] = set()
        if self.backend is None or not hasattr(self.backend, "stage_file"):
            return staged
        for att in atts:
            name = str(att_mod.get(att, "filename", "filename", "") or "")
            fid = str(att_mod.get(att, "fileId", "file_id", "") or "")
            if att_mod.get(att, "voice", "voice") or not fid or not safe_filename(name):
                continue
            data = await self._media_bytes(fid)
            if data is None:
                continue
            try:
                await self.backend.stage_file(f"/root/assessment/{name}", data)
            except Exception as exc:
                await self._event("orchestrator", "steer", f"could not stage {name}: {exc}"[:200])
                continue
            staged.add(name)
            if name not in self.assessment_files:
                self.assessment_files.append(name)
        return staged

    async def _read_operator_attachments(self, atts: list[dict] | None, message_id: str | None,
                                         *, stage: bool = True) -> media.Prepared:
        atts = list(atts or [])
        if not atts:
            return media.Prepared()
        if message_id:
            async with session_scope() as s:
                row = await s.get(ChatMessage, message_id)
            if row is not None and row.run_id == self.run_id and row.attachments:
                atts = [dict(a) for a in row.attachments]
        staged = await self._stage_operator_files(atts) if stage else set()
        prepared = await media.prepare(atts, main=self._main_model(), staged=staged,
                                       offline=settings.run_mode != "live")
        if prepared.cost or prepared.tokens:
            await self._book_usage({"usage_tokens": prepared.tokens, "cost": prepared.cost}, "helper")
        if prepared.updates and message_id:
            payload = await media.save_derived(message_id, prepared.updates)
            if payload is not None:
                await self.bus.publish_json(chat_channel(self.run_id), payload)
        for note in prepared.notices:
            await self._operator_notice(note)
        return prepared

    async def _operator_notice(self, text: str) -> None:
        await self._message_operator(text)

    _SHOW_MAX = 8
    _CAPTURE_PREFIXES = ("browser/", "mobile/")

    async def _show_to_operator(self, args: dict[str, Any]) -> dict[str, Any]:
        """Attach screenshots, found files or saved artifacts to an assistant chat message."""
        raw = args.get("items") or args.get("files") or args.get("item") or []
        refs = [raw] if isinstance(raw, str) else [str(r) for r in raw if str(r).strip()]
        caption = str(args.get("caption") or "").strip()[:2000]
        if not refs:
            return {"shown": False, "error": "items required: artifact keys, saved file ids or names, or paths"}
        lock: asyncio.Lock = self.__dict__.setdefault("_show_lock", asyncio.Lock())
        async with lock:
            return await self._show(refs, caption)

    async def _already_shown(self) -> set[str]:
        async with session_scope() as s:
            rows = await chat_repo.list_for_run(s, self.run_id)
        return {str(att_mod.get(a, "fileId", "file_id", "")) for m in rows if m.role == "assistant"
                for a in (m.attachments or [])}

    async def _show(self, refs: list[str], caption: str) -> dict[str, Any]:
        shown: list[dict] = []
        repeated: list[str] = []
        errors: list[str] = []
        before = await self._already_shown()
        for ref in refs[: self._SHOW_MAX]:
            try:
                row = await self._shown_file(ref.strip())
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if row.id in before:
                if row.filename not in repeated:
                    repeated.append(row.filename)
                continue
            if all(a["fileId"] != row.id for a in shown):
                shown.append(att_mod.payload(row))
        if not shown:
            out: dict[str, Any] = {"shown": False}
            if repeated:
                out["already_shown"] = repeated
                out["note"] = ("These files are already in the operator's chat from this run. Do not show "
                               "them again; refer to them in words if needed.")
            if errors:
                out["errors"] = errors
            return out
        async with session_scope() as s:
            msg = await chat_repo.create(s, self.run_id, "assistant", caption, attachments=shown)
            payload = {"id": msg.id, "runId": self.run_id, "role": "assistant", "text": caption, "options": None,
                       "attachments": shown, "priority": False, "ts": msg.ts}
        await self.bus.publish_json(chat_channel(self.run_id), payload)
        if caption:
            self._last_chat_text = caption
        await self._event("orchestrator", "net", f"showed the operator {len(shown)} file(s)")
        out = {"shown": True, "files": [a["filename"] for a in shown],
               "note": ("The operator can now see these files in the chat. Say in your report that you showed "
                        "them, so they are not shown again.")}
        if repeated:
            out["already_shown"] = repeated
        if errors:
            out["errors"] = errors
        return out

    async def _shown_file(self, ref: str):
        if not ref:
            raise ValueError("empty item")
        async with session_scope() as s:
            row = await files_repo.get(s, ref)
            if row is not None:
                if row.session_id != self.session_id:
                    raise ValueError(f"{ref} is not a file of this session")
                return row
            if ref.startswith(self._CAPTURE_PREFIXES):
                return await self._capture_file(s, ref)
            if safe_filename(ref):
                row = await files_repo.find_artifact(s, self.session_id, ref)
                if row is not None:
                    return row
        if ref.startswith("/"):
            saved = await self._save_file({"path": ref})
            if not saved.get("saved"):
                raise ValueError(str(saved.get("error") or f"could not save {ref}"))
            async with session_scope() as s:
                row = await files_repo.get(s, saved["id"])
            if row is not None:
                return row
        raise ValueError(f"nothing found for {ref}: pass an artifact key, a saved file id or name, or a path")

    async def _capture_file(self, s, key: str):
        bucket = settings.bucket_loot
        existing = await files_repo.find_by_key(s, self.session_id, bucket, key)
        if existing is not None:
            return existing
        owned = await loot_repo.list_for_session(s, self.session_id, kind="file")
        if not any(item.value == key for item in owned):
            raise ValueError(f"{key} is not a capture of this session")
        try:
            data = await storage.get_bytes(bucket, key)
        except Exception as exc:
            raise ValueError(f"could not read {key}: {exc}"[:200]) from None
        name = key.rsplit("/", 1)[-1] or "capture"
        ctype = att_mod.content_type_for(name, None, data[:64])
        return await files_repo.create(s, {
            "session_id": self.session_id, "bucket": bucket, "object_key": key, "filename": name,
            "kind": "screenshot" if att_mod.kind_of(ctype, name) == "image" else "capture",
            "content_type": ctype, "size": len(data), "visibility": "private", "source": "agent",
        })
