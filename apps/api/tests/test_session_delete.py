import asyncio

import httpx
import pytest
from app.main import app
from botocore.exceptions import ClientError
from langgraph.checkpoint.base import empty_checkpoint
from redcell_core import seed
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import checkpoint
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.storage import storage

ADMIN = {"username": "admin", "password": "admin"}


async def _client() -> httpx.AsyncClient:
    await seed.bootstrap()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    assert (await c.post("/api/v1/auth/login", json=ADMIN)).status_code == 200
    return c


async def _session(c: httpx.AsyncClient, name: str) -> str:
    made = await c.post("/api/v1/sessions", json={"name": name, "client": "QA", "scope": ["*.t"],
                                                  "targets": ["https://t"]})
    assert made.status_code == 200, made.text
    return made.json()["id"]


async def _upload(c: httpx.AsyncClient, sid: str, name: str, data: bytes) -> str:
    r = await c.post(f"/api/v1/sessions/{sid}/files", files={"file": (name, data, "text/plain")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def _attach(c: httpx.AsyncClient, sid: str, name: str, data: bytes) -> str:
    r = await c.post(f"/api/v1/sessions/{sid}/attachments", files={"file": (name, data, "text/plain")})
    assert r.status_code == 200, r.text
    return r.json()["fileId"]


async def _report(sid: str, data: bytes) -> tuple[str, str]:
    key = f"{sid}/report/out.json"
    await storage.put(settings.bucket_reports, key, data, "application/json")
    async with session_scope() as s:
        file = await files_repo.create(s, {
            "session_id": sid, "bucket": settings.bucket_reports, "object_key": key, "filename": "out.json",
            "kind": "report", "content_type": "application/json", "size": len(data), "visibility": "private",
            "source": "report-generator",
        })
        report = await reports_repo.create(s, sid, "Final", ["json"])
        await reports_repo.update(s, report.id, {"status": "ready", "file_id": file.id, "artifacts": {"json": file.id}})
        return report.id, file.id


async def _key(fid: str) -> tuple[str, str]:
    async with session_scope() as s:
        row = await files_repo.get(s, fid)
        return row.bucket, row.object_key


async def _gone(bucket: str, key: str) -> bool:
    try:
        await storage.get_bytes(bucket, key)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return True
        raise
    return False


async def test_deleting_a_session_removes_its_files_and_reports():
    c = await _client()
    sid = await _session(c, "delete me")
    other = await _session(c, "keep me")
    uploaded = await _upload(c, sid, "scope.txt", b"scope")
    attached = await _attach(c, sid, "notes.txt", b"notes")
    report_id, report_file = await _report(sid, b"{}")
    kept = await _upload(c, other, "other.txt", b"other")
    mine = [uploaded, attached, report_file]
    keys = [await _key(f) for f in mine]
    kept_key = await _key(kept)
    await storage.put(settings.bucket_uploads, f"thumbs/{attached}", b"thumb", "image/png")

    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204

    assert (await c.get(f"/api/v1/sessions/{sid}")).status_code == 404
    for fid in mine:
        assert (await c.get(f"/api/v1/files/{fid}")).status_code == 404
    assert (await c.get(f"/api/v1/reports/{report_id}")).status_code == 404
    for bucket, key in keys:
        assert await _gone(bucket, key)
    assert await _gone(settings.bucket_uploads, f"thumbs/{attached}")
    assert not await _gone(*kept_key)
    assert (await c.get(f"/api/v1/files/{kept}")).content == b"other"
    assert (await c.delete(f"/api/v1/sessions/{other}")).status_code == 204


async def test_an_object_another_session_still_uses_is_kept():
    c = await _client()
    sid = await _session(c, "owner")
    other = await _session(c, "sharer")
    fid = await _upload(c, sid, "shared.txt", b"shared")
    bucket, key = await _key(fid)
    async with session_scope() as s:
        twin = await files_repo.create(s, {
            "session_id": other, "bucket": bucket, "object_key": key, "filename": "shared.txt",
            "kind": "upload", "content_type": "text/plain", "size": 6, "visibility": "private", "source": "operator",
        })
        twin_id = twin.id

    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204

    assert (await c.get(f"/api/v1/files/{fid}")).status_code == 404
    assert (await c.get(f"/api/v1/files/{twin_id}")).content == b"shared"
    assert (await c.delete(f"/api/v1/sessions/{other}")).status_code == 204
    assert await _gone(bucket, key)


async def test_a_storage_failure_keeps_the_session_with_only_files_that_still_exist(monkeypatch):
    c = await _client()
    sid = await _session(c, "retry me")
    first = await _upload(c, sid, "a.txt", b"a")
    second = await _upload(c, sid, "b.txt", b"b")
    stuck = await _key(second)
    real = storage.delete

    async def flaky(bucket: str, key: str) -> None:
        if (bucket, key) == stuck:
            raise ClientError({"Error": {"Code": "InternalError", "Message": "down"}}, "DeleteObject")
        await real(bucket, key)

    monkeypatch.setattr(storage, "delete", flaky)
    failed = await c.delete(f"/api/v1/sessions/{sid}")
    assert failed.status_code == 502

    assert (await c.get(f"/api/v1/sessions/{sid}")).status_code == 200
    listed = {f["id"] for f in (await c.get(f"/api/v1/sessions/{sid}/files")).json()}
    assert second in listed
    for fid in listed:
        assert (await c.get(f"/api/v1/files/{fid}")).status_code == 200
    assert first not in listed

    monkeypatch.setattr(storage, "delete", real)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    assert await _gone(*stuck)
    assert (await c.get(f"/api/v1/files/{second}")).status_code == 404


async def test_a_kept_report_lists_only_the_artifacts_that_still_exist(monkeypatch):
    c = await _client()
    sid = await _session(c, "half deleted report")
    report_id, json_file = await _report(sid, b"{}")
    stuck = await _key(json_file)
    pdf_key = f"{sid}/report/out.pdf"
    await storage.put(settings.bucket_reports, pdf_key, b"%PDF", "application/pdf")
    async with session_scope() as s:
        pdf = await files_repo.create(s, {
            "session_id": sid, "bucket": settings.bucket_reports, "object_key": pdf_key, "filename": "out.pdf",
            "kind": "report", "content_type": "application/pdf", "size": 4, "visibility": "private",
            "source": "report-generator",
        })
        await reports_repo.update(s, report_id, {"file_id": pdf.id, "artifacts": {"pdf": pdf.id, "json": json_file}})
    real = storage.delete

    async def flaky(bucket: str, key: str) -> None:
        if (bucket, key) == stuck:
            raise ClientError({"Error": {"Code": "InternalError", "Message": "down"}}, "DeleteObject")
        await real(bucket, key)

    monkeypatch.setattr(storage, "delete", flaky)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 502

    async with session_scope() as s:
        report = await reports_repo.get(s, report_id)
        assert report.artifacts == {"json": json_file}
        assert report.file_id is None

    monkeypatch.setattr(storage, "delete", real)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    assert (await c.get(f"/api/v1/reports/{report_id}")).status_code == 404


async def test_two_rows_for_one_object_are_both_kept_when_its_delete_fails(monkeypatch):
    c = await _client()
    sid = await _session(c, "same key twice")
    first = await _upload(c, sid, "a.txt", b"a")
    bucket, key = await _key(first)
    async with session_scope() as s:
        twin = await files_repo.create(s, {
            "session_id": sid, "bucket": bucket, "object_key": key, "filename": "a.txt",
            "kind": "upload", "content_type": "text/plain", "size": 1, "visibility": "private", "source": "operator",
        })
        twin_id = twin.id
    real = storage.delete
    calls = []

    async def fails_once(b: str, k: str) -> None:
        if (b, k) == (bucket, key):
            calls.append(k)
            if len(calls) == 1:
                raise ClientError({"Error": {"Code": "InternalError", "Message": "down"}}, "DeleteObject")
        await real(b, k)

    monkeypatch.setattr(storage, "delete", fails_once)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 502

    assert len(calls) == 1
    for fid in (first, twin_id):
        assert (await c.get(f"/api/v1/files/{fid}")).content == b"a"

    monkeypatch.setattr(storage, "delete", real)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    assert await _gone(bucket, key)


async def test_an_object_already_removed_is_not_deleted_again_for_its_second_row(monkeypatch):
    c = await _client()
    sid = await _session(c, "same key, second delete would fail")
    first = await _upload(c, sid, "a.txt", b"a")
    bucket, key = await _key(first)
    async with session_scope() as s:
        await files_repo.create(s, {
            "session_id": sid, "bucket": bucket, "object_key": key, "filename": "a.txt",
            "kind": "upload", "content_type": "text/plain", "size": 1, "visibility": "private", "source": "operator",
        })
    real = storage.delete
    calls = []

    async def fails_the_second_time(b: str, k: str) -> None:
        if (b, k) == (bucket, key):
            calls.append(k)
            if len(calls) > 1:
                raise ClientError({"Error": {"Code": "InternalError", "Message": "down"}}, "DeleteObject")
        await real(b, k)

    monkeypatch.setattr(storage, "delete", fails_the_second_time)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    assert len(calls) == 1
    assert await _gone(bucket, key)


async def test_deleting_an_unknown_session_is_a_404():
    c = await _client()
    assert (await c.delete("/api/v1/sessions/ses_missing")).status_code == 404


async def test_deleting_a_session_removes_the_saved_conversation_of_its_runs(monkeypatch):
    monkeypatch.setattr(checkpoint, "_saver", None)
    monkeypatch.setattr(settings, "checkpoint_enabled", True)
    saver = await checkpoint.get_checkpointer()
    monkeypatch.setattr(settings, "checkpoint_enabled", False)
    c = await _client()
    sid = await _session(c, "delete me")
    other = await _session(c, "keep me")
    threads = {}
    async with session_scope() as s:
        for session_id in (sid, other):
            run = await runs_repo.create(s, {"session_id": session_id, "name": "run", "status": "completed",
                                             "model": "m", "provider": "p", "kind": "engagement"})
            threads[session_id] = {"configurable": {"thread_id": run.id, "checkpoint_ns": ""}}
    for config in threads.values():
        await saver.aput(config, empty_checkpoint(), {}, {})
        assert await saver.aget_tuple(config) is not None

    try:
        assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204
        assert await saver.aget_tuple(threads[sid]) is None
        assert await saver.aget_tuple(threads[other]) is not None
        assert (await c.delete(f"/api/v1/sessions/{other}")).status_code == 204
    finally:
        await saver.conn.close()


async def test_a_failed_checkpoint_cleanup_keeps_the_session_and_can_be_retried(monkeypatch):
    c = await _client()
    sid = await _session(c, "retry me")
    fid = await _upload(c, sid, "a.txt", b"a")
    forget = checkpoint.forget

    async def broken(s, run_ids):
        raise RuntimeError("the database is busy")

    monkeypatch.setattr(checkpoint, "forget", broken)
    with pytest.raises(RuntimeError):
        await c.delete(f"/api/v1/sessions/{sid}")
    assert (await c.get(f"/api/v1/sessions/{sid}")).status_code == 200
    async with session_scope() as s:
        assert await files_repo.get(s, fid) is None

    monkeypatch.setattr(checkpoint, "forget", forget)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204


@pytest.mark.parametrize("status", ["queued", "running", "paused"])
async def test_a_session_with_a_live_run_is_kept_with_its_files(status):
    c = await _client()
    sid = await _session(c, "busy")
    fid = await _upload(c, sid, "scope.txt", b"scope")
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": sid, "name": "r", "status": status, "model": "m"})
        rid = run.id

    refused = await c.delete(f"/api/v1/sessions/{sid}")

    assert refused.status_code == 409 and "run in progress" in refused.json()["detail"]
    assert (await c.get(f"/api/v1/sessions/{sid}")).status_code == 200
    assert (await c.get(f"/api/v1/files/{fid}")).content == b"scope"
    assert (await c.get(f"/api/v1/runs/{rid}")).json()["status"] == status
    async with session_scope() as s:
        await runs_repo.set_status(s, rid, "stopped")
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204


async def test_a_run_cannot_start_while_its_session_is_being_deleted(monkeypatch):
    c = await _client()
    sid = await _session(c, "race")
    await _upload(c, sid, "scope.txt", b"scope")
    started = []
    remove = storage.delete

    async def slow(bucket, key):
        if not started:
            started.append(asyncio.create_task(c.post(f"/api/v1/sessions/{sid}/runs", json={"instruction": "go"})))
            await asyncio.sleep(0.5)
            assert not started[0].done()
        await remove(bucket, key)

    monkeypatch.setattr(storage, "delete", slow)
    assert (await c.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    assert (await started[0]).status_code == 404
