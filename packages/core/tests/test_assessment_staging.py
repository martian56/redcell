"""Run-start staging must not let an older upload shadow a newer one (issue #584)."""

from types import SimpleNamespace

import pytest
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner, _newest_per_filename
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.storage import storage


def _row(rid: str, filename: str, created_at: str, kind: str) -> SimpleNamespace:
    return SimpleNamespace(id=rid, filename=filename, created_at=created_at, kind=kind)


def test_newest_upload_wins_on_name_collision():
    # Assessment rows are listed before chat rows, so the newest app.apk is a chat
    # upload and the older one is an assessment upload. The newer one must survive.
    old_assessment = _row("a1", "app.apk", "2026-01-01T10:00:00+00:00", "assessment")
    new_chat = _row("c2", "app.apk", "2026-01-02T10:00:00+00:00", "chat")
    other = _row("a3", "notes.txt", "2026-01-01T09:00:00+00:00", "assessment")

    kept = _newest_per_filename([old_assessment, other, new_chat])

    assert [r.id for r in kept] == ["a3", "c2"]
    assert sum(1 for r in kept if r.filename == "app.apk") == 1


class _Bus:
    async def publish_json(self, channel, payload):
        return None


class _Backend:
    def __init__(self):
        self.staged = {}

    async def stage_file(self, path, data):
        self.staged[path] = data


@pytest.mark.asyncio
@pytest.mark.parametrize("older,newer", [("assessment", "assessment"), ("chat", "chat"), ("chat", "assessment"),
                                         ("assessment", "chat")])
async def test_a_run_stages_the_newest_upload(older, newer):
    await storage.ensure_buckets()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Staging", "client": "QA", "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "model": "deepseek-v4-pro", "provider": "deepseek"})
        for kind, body in ((older, b"old build"), (newer, b"fixed build")):
            key = f"{ses.id}/{body.decode()}/app.apk"
            await storage.put(settings.bucket_uploads, key, body, "application/octet-stream")
            row = await files_repo.create(s, {"session_id": ses.id, "bucket": settings.bucket_uploads,
                                              "object_key": key, "filename": "app.apk", "kind": kind, "size": len(body)})
            if kind == "chat":
                await chat_repo.create(s, run.id, "operator", "the build", attachments=[
                    {"fileId": row.id, "filename": "app.apk", "contentType": "application/octet-stream", "size": row.size}])
    r = LiveRunner(_Bus(), run.id)
    await r._load()
    r.backend = _Backend()
    await r._stage_assessment_files()
    assert r.backend.staged == {"/root/assessment/app.apk": b"fixed build"}
    assert r.assessment_files == ["app.apk"]


async def _chat_file(s, ses, name: str, body: bytes, kind: str = "chat"):
    key = f"{ses.id}/{kind}/{body.decode()}/{name}"
    await storage.put(settings.bucket_uploads, key, body, "application/octet-stream")
    return await files_repo.create(s, {"session_id": ses.id, "bucket": settings.bucket_uploads, "object_key": key,
                                       "filename": name, "kind": kind, "size": len(body)})


async def _staged_for(session_id: str, run_id: str) -> dict:
    r = LiveRunner(_Bus(), run_id)
    await r._load()
    r.backend = _Backend()
    await r._stage_assessment_files()
    return r.backend.staged


@pytest.mark.asyncio
async def test_a_run_stages_only_the_chat_files_that_were_sent():
    await storage.ensure_buckets()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Sent only", "client": "QA", "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "model": "deepseek-v4-pro", "provider": "deepseek"})
        sent = await _chat_file(s, ses, "scope.txt", b"scope")
        sent_later = await _chat_file(s, ses, "app.apk", b"sent build")
        await _chat_file(s, ses, "wrong-client.pdf", b"removed")
        await _chat_file(s, ses, "app.apk", b"never sent build")
        await _chat_file(s, ses, "brief.docx", b"assessment", kind="assessment")
        for text, files in (("first", [sent]), ("second", [sent_later])):
            await chat_repo.create(s, run.id, "operator", text, attachments=[
                {"fileId": f.id, "filename": f.filename, "contentType": "text/plain", "size": f.size} for f in files])
    assert await _staged_for(ses.id, run.id) == {
        "/root/assessment/scope.txt": b"scope",
        "/root/assessment/app.apk": b"sent build",
        "/root/assessment/brief.docx": b"assessment",
    }


@pytest.mark.asyncio
async def test_a_run_stages_no_chat_file_when_no_message_carried_one():
    await storage.ensure_buckets()
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Nothing sent", "client": "QA", "scope": [], "targets": []})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "model": "deepseek-v4-pro", "provider": "deepseek"})
        await _chat_file(s, ses, "wrong-client.pdf", b"removed")
        await chat_repo.create(s, run.id, "operator", "no files here")
    assert await _staged_for(ses.id, run.id) == {}
