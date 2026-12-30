"""FastAPI dependencies: DB session, current-user guard, list-query params."""

from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Query
from redcell_core.db import SessionLocal
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.security import current_user  # noqa: F401  re-exported
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = ["db", "current_user", "ListParams", "list_params", "require_session"]


async def _transaction() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def db(session: AsyncSession = Depends(_transaction, scope="function")) -> AsyncSession:
    return session


@dataclass
class ListParams:
    """Common list controls; limit=None returns all rows."""
    q: str | None = None
    limit: int | None = None
    offset: int = 0


def list_params(
    q: str | None = Query(None, description="Case-insensitive search over the list's key fields."),
    limit: int | None = Query(None, ge=1, le=1000, description="Max rows to return (omit for all)."),
    offset: int = Query(0, ge=0, description="Rows to skip (for pagination)."),
) -> ListParams:
    return ListParams(q=q, limit=limit, offset=offset)


ListDep = Depends(list_params)


async def require_session(s: AsyncSession, sid: str) -> None:
    if await sessions_repo.get(s, sid) is None:
        raise HTTPException(404, "session not found")
