"""Reordering the chat queue and delivering from it take the same lock before they read the order."""

from __future__ import annotations

from types import SimpleNamespace

from redcell_core.repositories import chat_queue
from sqlalchemy.dialects import postgresql

RUN = "run-1"


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    def _note(self, stmt):
        self.statements.append(str(stmt.compile(dialect=postgresql.dialect())))

    async def execute(self, stmt):
        self._note(stmt)

    async def scalars(self, stmt):
        self._note(stmt)
        return SimpleNamespace(all=lambda: self.rows, first=lambda: self.rows[0] if self.rows else None)

    async def flush(self):
        return None

    async def delete(self, row):
        self.rows.remove(row)

    def add(self, row):
        return None


def _row(mid, second):
    return SimpleNamespace(id=mid, run_id=RUN, text=mid, attachments=None, priority=False, playbooks=None,
                           ts=f"2027-01-01T00:00:0{second}+00:00", delivered=False)


def _locks_run_first(statements):
    first, second = statements
    return ("FROM runs" in first and first.endswith("FOR UPDATE") and "queued_messages" not in first
            and "FROM queued_messages" in second)


async def test_delivery_locks_the_run_before_it_reads_the_order():
    s = _Session([_row("a", 1), _row("b", 2)])
    await chat_queue.deliver_next(s, RUN)
    assert _locks_run_first(s.statements)


async def test_reordering_locks_the_run_before_it_reads_the_order():
    s = _Session([_row("a", 1), _row("b", 2)])
    assert await chat_queue.move_to_front(s, RUN, "b") is True
    assert _locks_run_first(s.statements)
