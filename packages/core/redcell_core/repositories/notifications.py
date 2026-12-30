from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..bus import bus, notifications_channel
from ..logs import get_logger
from ..models import Notification
from ..schemas import NotificationSettings
from . import ids
from . import settings as settings_repo

_KIND_PREF = {
    "run_completed": "run_finished",
    "run_failed": "run_failed",
    "finding": "critical_findings",
    "report_ready": "report_ready",
    "report_failed": "report_ready",
    "infra": "infra",
    "operator_question": "operator_questions",
    "operator_approval": "operator_questions",
    "update_available": "updates",
}


async def list_recent(
    s: AsyncSession, limit: int = 50, *, unread: bool = False, kinds: list[str] | None = None
) -> list[Notification]:
    stmt = select(Notification).order_by(Notification.created_at.desc()).limit(limit)
    if unread:
        stmt = stmt.where(Notification.read.is_(False))
    if kinds:
        stmt = stmt.where(Notification.kind.in_(kinds))
    rows = await s.execute(stmt)
    return list(rows.scalars().all())


def finding_link(session_id: str, finding_id: str) -> str:
    return f"findings?session={session_id}&finding={finding_id}"


def short(text: str, limit: int = 120) -> str:
    line = " ".join((text or "").split())
    return line if len(line) <= limit else f"{line[:limit - 3].rstrip()}..."


async def unread_count(s: AsyncSession) -> int:
    result = await s.execute(
        select(func.count()).select_from(Notification).where(Notification.read.is_(False))
    )
    return int(result.scalar_one())


async def mark_read(s: AsyncSession, notification_id: str) -> None:
    await s.execute(update(Notification).where(Notification.id == notification_id).values(read=True))
    await s.flush()


async def mark_all_read(s: AsyncSession) -> None:
    await s.execute(update(Notification).where(Notification.read.is_(False)).values(read=True))
    await s.flush()


async def create(
    s: AsyncSession, *, kind: str, title: str, body: str = "", link: str | None = None
) -> Notification:
    row = Notification(
        id=ids.new_id("ntf"),
        kind=kind,
        title=title,
        body=body,
        link=link,
        read=False,
        created_at=ids.now_iso(),
    )
    s.add(row)
    await s.flush()
    return row


async def exists(s: AsyncSession, *, kind: str, title: str) -> bool:
    stmt = select(Notification.id).where(Notification.kind == kind, Notification.title == title).limit(1)
    return (await s.scalar(stmt)) is not None


async def notify(
    s: AsyncSession, *, kind: str, title: str, body: str = "", link: str | None = None
) -> Notification | None:
    """Record a notification only when its category is enabled in settings."""
    pref_key = _KIND_PREF.get(kind)
    cfg = await settings_repo.get(s)
    prefs = {**NotificationSettings().model_dump(), **(cfg.notifications or {})}
    if pref_key is not None and not prefs.get(pref_key, False):
        return None
    row = await create(s, kind=kind, title=title, body=body, link=link)
    try:
        await bus.publish_json(notifications_channel(), {
            "id": row.id, "kind": row.kind, "title": row.title, "body": row.body,
            "link": row.link, "createdAt": row.created_at,
        })
    except Exception:
        get_logger("notifications").debug("live notification publish failed", exc_info=True)
    return row
