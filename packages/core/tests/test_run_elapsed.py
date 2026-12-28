import datetime as dt

import pytest
from redcell_core.db import session_scope
from redcell_core.repositories import runs as runs_repo


async def _run(status: str, **data) -> str:
    async with session_scope() as s:
        run = await runs_repo.create(s, {"session_id": "ses-elapsed", "name": "elapsed", "model": "m",
                                         "status": status, **data})
        return run.id


async def _rewind(rid: str, seconds: int) -> None:
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        since = dt.datetime.fromisoformat(run.active_since) - dt.timedelta(seconds=seconds)
        run.active_since = since.isoformat()


async def _meters(rid: str) -> tuple[int, str | None]:
    async with session_scope() as s:
        run = await runs_repo.get(s, rid)
        return run.elapsed_sec, run.active_since


async def _change(rid: str, status: str) -> None:
    async with session_scope() as s:
        assert await runs_repo.change_status(s, rid, status, allowed=("queued", "running", "paused", "stopped"))


async def test_only_time_spent_running_is_counted():
    rid = await _run("queued")
    assert await _meters(rid) == (0, None)
    total = 0
    for seconds, status in ((60, "paused"), (30, "stopped"), (15, "paused")):
        await _change(rid, "running")
        await _rewind(rid, seconds)
        await _change(rid, status)
        elapsed, since = await _meters(rid)
        total += seconds
        assert total <= elapsed <= total + 3
        assert since is None


async def test_stopping_a_paused_run_adds_nothing():
    rid = await _run("paused", elapsed_sec=90)
    await _change(rid, "stopped")
    assert await _meters(rid) == (90, None)


async def test_a_worker_that_claims_a_running_run_keeps_its_start():
    rid = await _run("running")
    await _rewind(rid, 40)
    before = await _meters(rid)
    async with session_scope() as s:
        assert await runs_repo.claim(s, rid)
        assert not await runs_repo.start_if_not_running(s, rid)
    assert await _meters(rid) == before


async def test_a_message_that_reopens_a_run_starts_a_new_stretch():
    rid = await _run("completed", elapsed_sec=50)
    async with session_scope() as s:
        assert await runs_repo.start_if_not_running(s, rid)
    elapsed, since = await _meters(rid)
    assert elapsed == 50 and since is not None


@pytest.mark.parametrize("end", [
    lambda s, rid: runs_repo.set_status(s, rid, "completed"),
    lambda s, rid: runs_repo.set_failed(s, rid, "provider error"),
    lambda s, rid: runs_repo.set_cut_short(s, rid, "budget"),
])
async def test_every_way_a_run_ends_books_its_active_time_once(end):
    rid = await _run("running")
    await _rewind(rid, 120)
    async with session_scope() as s:
        await end(s, rid)
    first = await _meters(rid)
    assert 120 <= first[0] <= 123 and first[1] is None
    async with session_scope() as s:
        await end(s, rid)
    assert await _meters(rid) == first
