"""Saved files that share a name keep their own content."""

import asyncio

import pytest
from redcell_core.db import session_scope
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import findings as findings_repo
from redcell_core.storage import storage
from test_show_to_operator import _Backend, _runner


@pytest.fixture
async def saver():
    await storage.ensure_buckets()
    return await _runner(_Backend({"/tmp/a/output.txt": b"first", "/tmp/b/output.txt": b"second"}))


async def _finding(r, title):
    async with session_scope() as s:
        return (await findings_repo.create(s, {"session_id": r.session_id, "run_id": r.run_id, "title": title,
                                               "severity": "low", "location": "/"})).id


async def _saved(r):
    async with session_scope() as s:
        rows = await files_repo.list_for_session(s, r.session_id, kind="artifact")
    return {f.filename: await storage.get_bytes(f.bucket, f.object_key) for f in rows}


async def test_the_evidence_of_a_finding_is_not_replaced(saver):
    one, two = await _finding(saver, "One"), await _finding(saver, "Two")
    a = await saver._save_file({"path": "/tmp/a/output.txt", "findingId": one})
    b = await saver._save_file({"path": "/tmp/b/output.txt", "findingId": two})
    assert (a["name"], b["name"]) == ("output.txt", "output-2.txt") and "output-2.txt" in b["note"]
    assert "note" not in a
    async with session_scope() as s:
        [first] = await files_repo.list_for_finding(s, saver.session_id, one)
        [second] = await files_repo.list_for_finding(s, saver.session_id, two)
    assert await storage.get_bytes(first.bucket, first.object_key) == b"first"
    assert await storage.get_bytes(second.bucket, second.object_key) == b"second"


async def test_a_changed_file_is_saved_next_to_the_old_one(saver):
    await saver._save_file({"path": "/tmp/a/output.txt"})
    saver.backend.files["/tmp/a/output.txt"] = b"later"
    assert (await saver._save_file({"path": "/tmp/a/output.txt"}))["name"] == "output-2.txt"
    assert await _saved(saver) == {"output.txt": b"first", "output-2.txt": b"later"}


async def test_an_unchanged_file_is_not_saved_twice(saver):
    fid = await _finding(saver, "One")
    a = await saver._save_file({"path": "/tmp/a/output.txt"})
    b = await saver._save_file({"path": "/tmp/b/output.txt"})
    again = await saver._save_file({"path": "/tmp/b/output.txt", "findingId": fid})
    assert again["unchanged"] and again["id"] == b["id"] != a["id"] and again["findingId"] == fid
    assert len(await _saved(saver)) == 2


async def test_one_file_can_be_evidence_for_two_findings(saver):
    ids = [await _finding(saver, t) for t in ("One", "Two")]
    out = [await saver._save_file({"path": "/tmp/a/output.txt", "findingId": i}) for i in ids]
    assert [o["findingId"] for o in out] == ids and out[0]["id"] != out[1]["id"]


async def test_agents_saving_at_the_same_moment_get_different_names(saver):
    out = await asyncio.gather(*(saver._save_file({"path": f"/tmp/{d}/output.txt"}) for d in "ab"))
    assert {o["name"] for o in out} == {"output.txt", "output-2.txt"}
    assert set((await _saved(saver)).values()) == {b"first", b"second"}


async def test_both_files_are_restored_and_can_be_loaded(saver):
    for d in "ab":
        await saver._save_file({"path": f"/tmp/{d}/output.txt"})
    await saver._stage_artifacts()
    staged = {k.rsplit("/", 1)[-1]: v for k, v in saver.backend.staged.items()}
    assert staged == {"output.txt": b"first", "output-2.txt": b"second"}
    out = await saver._load_file({"name": "output-2.txt", "dest": "/tmp/back.txt"})
    assert out["loaded"] and saver.backend.staged["/tmp/back.txt"] == b"second"
