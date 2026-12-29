import asyncio
import uuid
from typing import TypedDict

import pytest
import redcell_core.engine.checkpoint as cp
from langgraph.graph import END, StateGraph
from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


def test_checkpoint_uri_strips_async_driver():
    prev = settings.database_url
    try:
        settings.database_url = "postgresql+asyncpg://u:p@host:5432/db"
        assert cp._checkpoint_uri() == "postgresql://u:p@host:5432/db"
    finally:
        settings.database_url = prev


def test_disabled_returns_none():
    async def run():
        prev = settings.checkpoint_enabled
        settings.checkpoint_enabled = False
        cp._saver = None
        try:
            assert await cp.get_checkpointer() is None
        finally:
            settings.checkpoint_enabled = prev
            cp._saver = None

    asyncio.run(run())


def test_postgres_checkpointer_initializes():
    async def run():
        prev = settings.checkpoint_enabled
        settings.checkpoint_enabled = True
        cp._saver = None
        saver = None
        try:
            saver = await cp.get_checkpointer()
            assert saver is not None
            assert await cp.get_checkpointer() is saver
        finally:
            settings.checkpoint_enabled = prev
            pool = getattr(saver, "conn", None)
            if pool is not None:
                try:
                    await pool.close()
                except Exception:
                    pass
            cp._saver = None

    asyncio.run(run())


@pytest.fixture
async def saver():
    prev = settings.checkpoint_enabled
    settings.checkpoint_enabled = True
    cp._saver = None
    saver = await cp.get_checkpointer()
    yield saver
    settings.checkpoint_enabled = prev
    await saver.conn.close()
    cp._saver = None


class _State(TypedDict):
    messages: list
    steps: int


async def _step(state: _State) -> _State:
    return {"messages": state["messages"] + ["x" * 500], "steps": state["steps"] + 1}


async def _run_thread(saver, thread: str, steps: int):
    graph = StateGraph(_State)
    graph.add_node("step", _step)
    graph.set_entry_point("step")
    graph.add_conditional_edges("step", lambda s: END if s["steps"] >= steps else "step", {END: END, "step": "step"})
    app = graph.compile(checkpointer=saver)
    config = {"configurable": {"thread_id": thread}}
    await app.ainvoke({"messages": [], "steps": 0}, config=config, durability="sync")
    return app, config


async def _rows(saver, thread: str) -> dict[str, int]:
    out = {}
    async with saver.conn.connection() as conn:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            cur = await conn.execute(f"select count(*) as n from {table} where thread_id = %s", (thread,))
            out[table] = (await cur.fetchone())["n"]
    return out


async def test_prune_keeps_only_the_newest_checkpoint_of_a_run(saver):
    thread = f"run-{uuid.uuid4().hex}"
    app, config = await _run_thread(saver, thread, 6)
    before = await _rows(saver, thread)
    assert before["checkpoints"] >= 6

    await cp.prune(thread)

    after = await _rows(saver, thread)
    assert after["checkpoints"] == 1 and after["checkpoint_blobs"] < before["checkpoint_blobs"]
    assert len((await app.aget_state(config)).values["messages"]) == 6


async def test_forget_deletes_every_checkpoint_of_a_run_and_only_that_run(saver):
    gone, kept = f"run-{uuid.uuid4().hex}", f"run-{uuid.uuid4().hex}"
    await _run_thread(saver, gone, 3)
    await _run_thread(saver, kept, 3)

    async with session_scope() as s:
        await cp.forget(s, [])
        await cp.forget(s, [gone])

    assert set((await _rows(saver, gone)).values()) == {0}
    assert (await _rows(saver, kept))["checkpoints"] >= 3


async def test_forget_is_undone_when_the_transaction_fails(saver):
    thread = f"run-{uuid.uuid4().hex}"
    await _run_thread(saver, thread, 3)
    before = await _rows(saver, thread)

    with pytest.raises(RuntimeError):
        async with session_scope() as s:
            await cp.forget(s, [thread])
            raise RuntimeError("the session could not be deleted")

    assert await _rows(saver, thread) == before


async def test_a_run_whose_session_is_deleted_while_it_works_leaves_no_checkpoints(saver, monkeypatch):
    runs = {}
    async with session_scope() as s:
        for name in ("deleted", "kept"):
            session = await sessions_repo.create(s, {"name": name, "client": "C", "scope": ["t"], "targets": ["t"]})
            run = await runs_repo.create(s, {"session_id": session.id, "name": "run", "status": "running",
                                             "model": "m", "provider": "p", "kind": "engagement"})
            runs[name] = (session.id, run.id)

    async def work(self):
        if self.run_id == runs["deleted"][1]:
            async with session_scope() as s:
                await sessions_repo.delete(s, runs["deleted"][0])
        await _run_thread(saver, self.run_id, 3)
        return "idle"

    monkeypatch.setattr(LiveRunner, "_run", work)
    for _, run_id in runs.values():
        await LiveRunner(Bus("redis://unused"), run_id).run()
    async with session_scope() as s:
        for _, run_id in runs.values():
            await runs_repo.set_status(s, run_id, "completed")

    assert set((await _rows(saver, runs["deleted"][1])).values()) == {0}
    assert (await _rows(saver, runs["kept"][1]))["checkpoints"] >= 3
