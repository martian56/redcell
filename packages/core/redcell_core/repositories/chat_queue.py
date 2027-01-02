"""Operator messages sent while the chat is busy. Each waits here until the reply before it is done, and
becomes a chat message, with the same id, when it is delivered. A row marked delivered is a chat message whose
reply is not done yet, so that the reply can be given after a restart."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import schemas
from ..models import ChatMessage, QueuedMessage, Run, Session
from . import ids
from .runs import PLANNING


async def add(s: AsyncSession, run_id: str, text: str, *, attachments: list[dict] | None = None,
              priority: bool = False, playbooks: list[str] | None = None) -> QueuedMessage:
    row = QueuedMessage(id=ids.new_id("msg"), run_id=run_id, text=text, attachments=attachments,
                        priority=priority, playbooks=playbooks or None, ts=ids.now_iso(), delivered=False)
    s.add(row)
    await s.flush()
    return row


async def list_for_run(s: AsyncSession, run_id: str) -> list[QueuedMessage]:
    stmt = (select(QueuedMessage).where(QueuedMessage.run_id == run_id, ~QueuedMessage.delivered)
            .order_by(QueuedMessage.ts, QueuedMessage.id))
    return list((await s.scalars(stmt)).all())


async def waiting(s: AsyncSession, run_id: str) -> bool:
    """Whether a message of this run still has to be delivered or answered."""
    return await s.scalar(select(QueuedMessage.id).where(QueuedMessage.run_id == run_id).limit(1)) is not None


async def remove(s: AsyncSession, run_id: str, message_id: str) -> bool:
    """Take a message back. False when it was already delivered or removed."""
    result = await s.execute(
        delete(QueuedMessage).where(QueuedMessage.run_id == run_id, QueuedMessage.id == message_id,
                                    ~QueuedMessage.delivered))
    await s.flush()
    return (result.rowcount or 0) > 0


async def _lock(s: AsyncSession, run_id: str) -> None:
    """Hold the run's queue until the transaction ends. A statement of its own, since one that waits for a row
    lock keeps the order it read before the wait."""
    await s.execute(select(Run.id).where(Run.id == run_id).with_for_update())


async def move_to_front(s: AsyncSession, run_id: str, message_id: str) -> bool:
    """Make a waiting message the next one. The queue stays locked until the transaction ends, so nothing is
    delivered from it meanwhile. False when the message no longer waits."""
    await _lock(s, run_id)
    stmt = (select(QueuedMessage).where(QueuedMessage.run_id == run_id, ~QueuedMessage.delivered)
            .order_by(QueuedMessage.ts, QueuedMessage.id).with_for_update())
    rows = list((await s.scalars(stmt)).all())
    row = next((r for r in rows if r.id == message_id), None)
    if row is None:
        return False
    if row is not rows[0]:
        row.ts = before(rows[0].ts)
        await s.flush()
    return True


def before(ts: str) -> str:
    return (dt.datetime.fromisoformat(ts) - dt.timedelta(microseconds=1)).isoformat()


async def deliver_next(s: AsyncSession, run_id: str, to_run: str | None = None, *,
                       keep: bool = False) -> ChatMessage | None:
    """Move the oldest waiting message into the chat of its run, or of `to_run`. With `keep` it counts as
    unanswered until `answered` is called."""
    await _lock(s, run_id)
    stmt = (select(QueuedMessage).where(QueuedMessage.run_id == run_id, ~QueuedMessage.delivered)
            .order_by(QueuedMessage.ts, QueuedMessage.id).limit(1).with_for_update())
    row = (await s.scalars(stmt)).first()
    if row is None:
        return None
    msg = ChatMessage(id=row.id, run_id=to_run or run_id, role="operator", text=row.text,
                      attachments=row.attachments, priority=row.priority, playbooks=row.playbooks,
                      ts=ids.now_iso())
    if keep:
        row.delivered = True
    else:
        await s.delete(row)
    s.add(msg)
    await s.flush()
    return msg


async def hold(s: AsyncSession, msg: ChatMessage) -> None:
    """Count a message sent straight to the chat as unanswered until `answered` is called."""
    s.add(QueuedMessage(id=msg.id, run_id=msg.run_id, text=msg.text, attachments=msg.attachments,
                        priority=msg.priority, playbooks=msg.playbooks, ts=msg.ts, delivered=True))
    await s.flush()


async def unanswered(s: AsyncSession, run_id: str) -> QueuedMessage | None:
    """The oldest delivered message whose reply was cut off."""
    stmt = (select(QueuedMessage).where(QueuedMessage.run_id == run_id, QueuedMessage.delivered)
            .order_by(QueuedMessage.ts, QueuedMessage.id).limit(1))
    return (await s.scalars(stmt)).first()


async def answered(s: AsyncSession, message_id: str) -> None:
    await s.execute(delete(QueuedMessage).where(QueuedMessage.id == message_id, QueuedMessage.delivered))


async def runs_waiting(s: AsyncSession) -> list[str]:
    """The runs, other than planning chats, with messages that still wait for a reply."""
    stmt = (select(Run.id).join(Session, Session.id == Run.session_id)
            .where(Run.kind != PLANNING, Run.id.in_(select(QueuedMessage.run_id))))
    return list((await s.scalars(stmt)).all())


def as_message(row: QueuedMessage) -> schemas.ChatMessage:
    return schemas.ChatMessage(id=row.id, run_id=row.run_id, role="operator", text=row.text,
                               attachments=row.attachments, priority=row.priority, playbooks=row.playbooks,
                               ts=row.ts, queued=True)
