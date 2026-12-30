import httpx
import pytest
from app.main import app
from botocore.exceptions import ClientError
from redcell_core import seed
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.storage import storage


async def _file(s, sid: str, name: str, kind: str):
    key = f"{sid}/{name}"
    await storage.put(settings.bucket_reports, key, b"secret finding", "application/json")
    return await files_repo.create(s, {
        "session_id": sid, "bucket": settings.bucket_reports, "object_key": key, "filename": name, "kind": kind,
        "content_type": "application/json", "size": 14, "visibility": "private", "source": "report-generator"})


async def test_deleting_a_report_removes_its_files_and_nothing_else():
    await seed.bootstrap()
    await storage.ensure_buckets()
    async with session_scope() as s:
        sid = (await sessions_repo.create(s, {"name": "report delete", "client": "QA", "status": "active"})).id
        made = {fmt: await _file(s, sid, f"r.{fmt}", "report") for fmt in ("pdf", "json", "sarif")}
        other = await _file(s, sid, "other.json", "report")
        report = await reports_repo.create(s, sid, "R")
        await reports_repo.update(s, report.id, {
            "status": "ready", "artifacts": {fmt: f.id for fmt, f in made.items()}, "file_id": made["pdf"].id})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/") as c:
        assert (await c.post("auth/login", json={"username": "admin", "password": "admin"})).status_code == 200
        try:
            for f in made.values():
                assert (await c.get(f"files/{f.id}")).status_code == 200
            assert (await c.delete(f"reports/{report.id}")).status_code == 204
            assert (await c.get(f"reports/{report.id}")).status_code == 404
            for f in made.values():
                assert (await c.get(f"files/{f.id}")).status_code == 404
                with pytest.raises(ClientError):
                    await storage.get_bytes(f.bucket, f.object_key)
            assert (await c.get(f"files/{other.id}")).content == b"secret finding"
            assert (await c.delete(f"reports/{report.id}")).status_code == 404
        finally:
            await c.delete(f"files/{other.id}")
            await c.delete(f"sessions/{sid}")
