from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import CoverageEntry, Host
from . import ids


async def record_hit(s: AsyncSession, session_id: str, host_id: str, tool: str) -> CoverageEntry:
    stmt = select(CoverageEntry).where(
        CoverageEntry.session_id == session_id,
        CoverageEntry.host_id == host_id,
        CoverageEntry.tool == tool,
    )
    row = (await s.scalars(stmt)).first()
    if row is not None:
        row.hits += 1
        row.last_tested = ids.now_iso()
        await s.flush()
        return row
    row = CoverageEntry(
        id=ids.new_id("cv"),
        session_id=session_id,
        host_id=host_id,
        tool=tool,
        hits=1,
        last_tested=ids.now_iso(),
    )
    s.add(row)
    await s.flush()
    return row


async def stats(s: AsyncSession, session_id: str) -> dict:
    total_q = select(func.count()).select_from(Host).where(Host.session_id == session_id)
    total_hosts = (await s.scalar(total_q)) or 0

    tested_q = (
        select(func.count(func.distinct(CoverageEntry.host_id)))
        .where(CoverageEntry.session_id == session_id)
    )
    tested_hosts = (await s.scalar(tested_q)) or 0

    pct = round((tested_hosts / total_hosts * 100) if total_hosts > 0 else 0, 1)

    hits_q = select(func.sum(CoverageEntry.hits)).where(CoverageEntry.session_id == session_id)
    total_hits = (await s.scalar(hits_q)) or 0

    return {
        "total_hosts": total_hosts,
        "tested_hosts": tested_hosts,
        "coverage_pct": pct,
        "total_hits": total_hits,
    }


async def by_host(s: AsyncSession, session_id: str) -> list[dict]:
    hosts_q = select(Host).where(Host.session_id == session_id)
    hosts = list((await s.scalars(hosts_q)).all())

    cov_q = select(CoverageEntry).where(CoverageEntry.session_id == session_id)
    entries = list((await s.scalars(cov_q)).all())

    by_hid: dict[str, list[CoverageEntry]] = {}
    for e in entries:
        by_hid.setdefault(e.host_id, []).append(e)

    result = []
    for h in hosts:
        hentries = by_hid.get(h.id, [])
        tools = list({e.tool for e in hentries})
        hits = sum(e.hits for e in hentries)
        last_tested = max((e.last_tested for e in hentries), default=None)
        result.append({
            "host_id": h.id,
            "host": h.host,
            "ip": h.ip,
            "tools": tools,
            "hits": hits,
            "last_tested": last_tested,
            "tested": len(hentries) > 0,
        })
    return result


async def for_session(s: AsyncSession, session_id: str) -> list[CoverageEntry]:
    stmt = select(CoverageEntry).where(CoverageEntry.session_id == session_id)
    return list((await s.scalars(stmt)).all())
