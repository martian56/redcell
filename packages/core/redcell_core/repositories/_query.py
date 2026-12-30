"""Shared helpers so every list query supports search + pagination consistently."""

from __future__ import annotations

from sqlalchemy import and_, or_


def search(stmt, q: str | None, cols):
    """Case-insensitive OR match of `q` across the given columns (no-op if empty)."""
    if q and cols:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(or_(*[c.ilike(f"%{escaped}%", escape="\\") for c in cols]))
    return stmt


def owned_by(agent, agent_id, name, ts):
    """Rows of one agent. Rows written before agents were recorded by id are matched by name, within the
    time the agent worked, because a name can be used more than once in a run."""
    by_name = [agent_id.is_(None), name == agent.name]
    if agent.role != "root":
        by_name += [ts >= agent.started_at] if agent.started_at else []
        by_name += [ts <= agent.finished_at] if agent.finished_at else []
    return or_(agent_id == agent.id, and_(*by_name))


def paginate(stmt, limit: int | None, offset: int | None):
    """Apply offset/limit. limit=None returns everything (backward compatible)."""
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return stmt
