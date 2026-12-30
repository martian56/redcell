import pytest
from redcell_core.db import session_scope
from redcell_core.engine.reporting import generate as generate_mod
from redcell_core.models import Notification
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import reports as reports_repo
from redcell_core.repositories import sessions as sessions_repo
from sqlalchemy import func, select


@pytest.fixture
async def report():
    async with session_scope() as s:
        sid = (await sessions_repo.create(s, {"name": "report files", "client": "QA", "status": "active"})).id
        row = await reports_repo.create(s, sid, "T", ["json", "sarif"])
    yield row
    async with session_scope() as s:
        for f in await files_repo.list_for_session(s, sid):
            await files_repo.delete(s, f.id)
        await reports_repo.delete(s, row.id)
        await sessions_repo.delete(s, sid)


async def test_a_report_deleted_while_it_is_written_leaves_no_file(report, monkeypatch):
    stored = set()

    async def put(bucket, key, data, content_type):
        stored.add((bucket, key))
        async with session_scope() as s:
            await reports_repo.delete(s, report.id)

    async def remove(bucket, key):
        stored.remove((bucket, key))

    monkeypatch.setattr(generate_mod.storage, "put", put)
    monkeypatch.setattr(generate_mod.storage, "delete", remove)
    async with session_scope() as s:
        before = await s.scalar(select(func.count()).select_from(Notification))
    await generate_mod.generate_report(report.id)
    async with session_scope() as s:
        assert await files_repo.list_for_session(s, report.session_id) == []
        assert await s.scalar(select(func.count()).select_from(Notification)) == before
    assert stored == set()


async def test_a_report_that_fails_halfway_still_knows_the_files_it_made(report, monkeypatch):
    async def put(bucket, key, data, content_type):
        if key.endswith(".sarif.json"):
            raise RuntimeError("storage is full")

    monkeypatch.setattr(generate_mod.storage, "put", put)
    with pytest.raises(RuntimeError):
        await generate_mod.generate_report(report.id)
    async with session_scope() as s:
        row = await reports_repo.get(s, report.id)
        made = await files_repo.list_for_session(s, report.session_id)
    assert row.status == "failed"
    assert len(made) == 1 and reports_repo.file_ids(row) == [made[0].id]
