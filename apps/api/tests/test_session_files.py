import asyncio

import pytest
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import queue, seed
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.models import File, Report
from redcell_core.repositories import files as files_repo
from redcell_core.storage import storage
from sqlalchemy import func, select


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _stored() -> tuple[int, int]:
    async with session_scope() as s:
        return (await s.scalar(select(func.count()).select_from(File).where(File.session_id == "nope")),
                await s.scalar(select(func.count()).select_from(Report).where(Report.session_id == "nope")))


@pytest.fixture
def client(monkeypatch):
    async def fake_enqueue(func, *args, job_id=None):
        return None

    monkeypatch.setattr(queue, "enqueue", fake_enqueue)
    asyncio.run(_boot())
    with TestClient(app, base_url="http://testserver/api/v1/") as c:
        assert c.post("auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


def test_an_upload_over_the_limit_is_refused(client, monkeypatch):
    monkeypatch.setattr(settings, "upload_max_mb", 0.001)
    sid = client.post("sessions/draft", json={}).json()["id"]
    try:
        big = client.post(f"sessions/{sid}/files", files={"file": ("app.apk", b"x" * 1049)})
        assert big.status_code == 413
        assert big.json()["detail"] == "app.apk is too large. Files can be up to 0.001 MB."
        assert client.get(f"sessions/{sid}/files").json() == []
        ok = client.post(f"sessions/{sid}/files", files={"file": ("app.apk", b"x" * 1048)})
        assert ok.status_code == 200 and ok.json()["size"] == 1048
        client.delete(f"files/{ok.json()['id']}")
    finally:
        client.delete(f"sessions/{sid}")


def test_the_reports_list_can_be_searched_and_paged(client):
    sid = client.post("sessions/draft", json={}).json()["id"]
    try:
        for title in ("First audit", "Second audit"):
            assert client.post(f"sessions/{sid}/reports", json={"title": title}).status_code == 200

        def titles(**params):
            return [r["title"] for r in client.get(f"sessions/{sid}/reports", params=params).json()]

        assert titles() == ["Second audit", "First audit"]
        assert titles(limit=1) == ["Second audit"]
        assert titles(limit=1, offset=1) == ["First audit"]
        assert titles(q="first") == ["First audit"]
    finally:
        client.delete(f"sessions/{sid}")


def test_an_unknown_session_is_a_404_and_stores_nothing(client):
    answers = [
        client.post("sessions/nope/files", files={"file": ("a.txt", b"a")}),
        client.get("sessions/nope/files"),
        client.get("sessions/nope/findings/nope/files"),
        client.get("sessions/nope/reports"),
        client.post("sessions/nope/reports", json={"title": "R"}),
    ]
    assert [(r.status_code, r.json()) for r in answers] == [(404, {"detail": "session not found"})] * 5
    assert client.portal.call(_stored) == (0, 0)


async def _drop_object(fid: str) -> None:
    async with session_scope() as s:
        row = await files_repo.get(s, fid)
        await storage.delete(row.bucket, row.object_key)


def test_a_file_that_is_gone_from_storage_is_a_404(client):
    sid = client.post("sessions/draft", json={}).json()["id"]
    try:
        fid = client.post(f"sessions/{sid}/files", files={"file": ("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 200_000)}).json()["id"]
        assert len(client.get(f"files/{fid}").content) == 200_008
        empty = client.post(f"sessions/{sid}/files", files={"file": ("empty.txt", b"")}).json()["id"]
        assert client.get(f"files/{empty}").content == b""
        client.portal.call(_drop_object, fid)
        for path in (f"files/{fid}", f"files/{fid}/view"):
            r = client.get(path)
            assert (r.status_code, r.json()) == (404, {"detail": "This file is no longer in storage."}), path
    finally:
        client.delete(f"sessions/{sid}")
