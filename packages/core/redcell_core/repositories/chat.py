from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ChatMessage, Run
from . import ids


async def list_for_run(s: AsyncSession, run_id: str, *, role: str | None = None,
                       q: str | None = None, limit: int | None = None, offset: int = 0) -> list[ChatMessage]:
    from ._query import paginate, search
    stmt = select(ChatMessage).where(ChatMessage.run_id == run_id)
    if role:
        stmt = stmt.where(ChatMessage.role == role)
    stmt = search(stmt, q, [ChatMessage.text])
    stmt = paginate(stmt.order_by(ChatMessage.ts), limit, offset)
    return list((await s.scalars(stmt)).all())


async def list_for_session(s: AsyncSession, session_id: str, *, role: str | None = None,
                           q: str | None = None, limit: int | None = None,
                           offset: int = 0) -> list[ChatMessage]:
    from ._query import paginate, search
    run_ids = select(Run.id).where(Run.session_id == session_id)
    stmt = select(ChatMessage).where(ChatMessage.run_id.in_(run_ids))
    if role:
        stmt = stmt.where(ChatMessage.role == role)
    stmt = search(stmt, q, [ChatMessage.text])
    stmt = paginate(stmt.order_by(ChatMessage.ts, ChatMessage.id), limit, offset)
    return list((await s.scalars(stmt)).all())


async def attached_file_ids(s: AsyncSession, session_id: str) -> set[str]:
    run_ids = select(Run.id).where(Run.session_id == session_id)
    stmt = select(ChatMessage.attachments).where(ChatMessage.run_id.in_(run_ids), ChatMessage.role == "operator")
    return {a["fileId"] for items in (await s.scalars(stmt)).all() for a in items or [] if a.get("fileId")}


async def last_for_run(s: AsyncSession, run_id: str, role: str) -> ChatMessage | None:
    stmt = (select(ChatMessage).where(ChatMessage.run_id == run_id, ChatMessage.role == role)
            .order_by(ChatMessage.ts.desc(), ChatMessage.id.desc()).limit(1))
    return (await s.scalars(stmt)).first()


async def newest(s: AsyncSession, run_id: str) -> ChatMessage | None:
    stmt = (select(ChatMessage).where(ChatMessage.run_id == run_id)
            .order_by(ChatMessage.ts.desc(), ChatMessage.id.desc()).limit(1))
    return (await s.scalars(stmt)).first()


async def counts_by_run(s: AsyncSession, run_ids: list[str]) -> dict[str, int]:
    if not run_ids:
        return {}
    stmt = (select(ChatMessage.run_id, func.count())
            .where(ChatMessage.run_id.in_(run_ids)).group_by(ChatMessage.run_id))
    return {rid: int(n) for rid, n in (await s.execute(stmt)).all()}


async def create(s: AsyncSession, run_id: str, role: str, text: str,
                 options: list[str] | None = None,
                 attachments: list[dict] | None = None,
                 priority: bool = False,
                 playbooks: list[str] | None = None,
                 card: dict | None = None) -> ChatMessage:
    row = ChatMessage(id=ids.new_id("msg"), run_id=run_id, role=role, text=text,
                      options=options, attachments=attachments, priority=priority,
                      playbooks=playbooks or None, card=card, ts=ids.now_iso())
    s.add(row)
    await s.flush()
    return row
