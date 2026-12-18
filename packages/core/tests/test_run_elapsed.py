from contextlib import asynccontextmanager

import pytest
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.runner import LiveRunner


@pytest.fixture
def booked(monkeypatch):
    calls = []

    @asynccontextmanager
    async def scope():
        yield object()

    async def set_meters(_s, rid, tokens, cost, elapsed):
        calls.append((rid, tokens, cost, elapsed))
        return 0

    monkeypatch.setattr(runner_mod, "session_scope", scope)
    monkeypatch.setattr(runner_mod.runs_repo, "set_meters", set_meters)
    monkeypatch.setattr(runner_mod.time, "monotonic", lambda: 1000.0)
    return calls


@pytest.mark.asyncio
async def test_book_elapsed_adds_whole_seconds(booked):
    await LiveRunner(object(), "run-elapsed")._book_elapsed(958.4)
    assert booked == [("run-elapsed", 0, 0.0, 41)]


@pytest.mark.asyncio
async def test_book_elapsed_skips_a_zero_length_run(booked):
    await LiveRunner(object(), "run-elapsed")._book_elapsed(1000.0)
    assert booked == []


@pytest.mark.asyncio
async def test_book_elapsed_survives_a_database_error(monkeypatch, booked):
    async def boom(*_a):
        raise RuntimeError("db down")

    monkeypatch.setattr(runner_mod.runs_repo, "set_meters", boom)
    await LiveRunner(object(), "run-elapsed")._book_elapsed(900.0)
