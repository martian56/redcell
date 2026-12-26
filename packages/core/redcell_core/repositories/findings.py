from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Agent, Decision, Finding
from . import ids

_HOST_ALIASES = {"localhost", "127.0.0.1", "::1", "[::1]"}
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://")


def _canonical_host(authority: str) -> str:
    if authority.startswith("["):
        end = authority.find("]")
        host, port = (authority[: end + 1], authority[end + 1:]) if end != -1 else (authority, "")
    else:
        host, sep, rest = authority.partition(":")
        port = f"{sep}{rest}" if sep else ""
    if host in _HOST_ALIASES:
        host = "127.0.0.1"
    return host + port


def canonical_location(loc: str | None) -> str:
    """Normalize a finding location so loopback aliases, scheme, case, and a
    trailing slash do not read as different assets (localhost:6379 == 127.0.0.1:6379)."""
    s = (loc or "").strip().lower()
    s = _SCHEME_RE.sub("", s).rstrip("/")
    if not s:
        return ""
    authority, sep, rest = s.partition("/")
    return _canonical_host(authority) + sep + rest

# Triage states an operator can set. "candidate" is the default an agent records
# under; "verified" is confirmed; "dismissed" is a false positive or duplicate
# and is excluded from generated reports.
VALID_STATUSES = ("candidate", "verified", "dismissed", "inconclusive")


async def list_for_session(
    s: AsyncSession,
    sid: str,
    *,
    severity: str | None = None,
    status: str | None = None,
    q: str | None = None,
    owner: Agent | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[Finding]:
    from ._query import owned_by, paginate, search

    stmt = select(Finding).where(Finding.session_id == sid)
    if owner is not None:
        stmt = stmt.where(Finding.decision_id.in_(select(Decision.id).where(
            Decision.run_id == owner.run_id, owned_by(owner, Decision.agent_id, Decision.agent, Decision.ts))))
    if severity:
        stmt = stmt.where(Finding.severity == severity)
    if status:
        stmt = stmt.where(Finding.status == status)
    stmt = search(stmt, q, [Finding.title, Finding.location, Finding.cwe])
    stmt = paginate(stmt.order_by(Finding.created_at.desc()), limit, offset)
    return list((await s.scalars(stmt)).all())


async def get(s: AsyncSession, fid: str) -> Finding | None:
    return await s.get(Finding, fid)


async def lock(s: AsyncSession, fid: str) -> Finding | None:
    stmt = select(Finding).where(Finding.id == fid).with_for_update().execution_options(populate_existing=True)
    return await s.scalar(stmt)


async def lock_session(s: AsyncSession, session_id: str) -> None:
    """Hold off other recordings of findings in this session until the transaction ends."""
    await s.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"findings:{session_id}"))))


async def counts_by_run(s: AsyncSession, run_ids: list[str]) -> dict[str, int]:
    if not run_ids:
        return {}
    stmt = (select(Finding.run_id, func.count())
            .where(Finding.run_id.in_(run_ids)).group_by(Finding.run_id))
    return {rid: int(n) for rid, n in (await s.execute(stmt)).all()}


_SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def severity_rank(value: str | None) -> int:
    return _SEVERITY_RANK.get((value or "info").lower(), 0)


def max_severity(a: str | None, b: str | None) -> str:
    sa, sb = (a or "info"), (b or "info")
    return sa if _SEVERITY_RANK.get(sa.lower(), 0) >= _SEVERITY_RANK.get(sb.lower(), 0) else sb


async def find_open_duplicate(s: AsyncSession, session_id: str, location: str, cwe) -> Finding | None:
    """An open finding on the same asset+port with the same CWE class is the same issue
    restated. Returns it so the caller can refine it instead of filing a duplicate.
    Dedupe needs both a location and a resolvable CWE; without them it returns None."""
    from ..cwe import normalize_cwe_id

    norm = normalize_cwe_id(cwe)
    if not location or not norm:
        return None
    target = canonical_location(location)
    stmt = (
        select(Finding)
        .where(
            Finding.session_id == session_id,
            Finding.cwe == norm,
            Finding.status != "dismissed",
        )
        .order_by(Finding.created_at.asc())
    )
    for row in (await s.scalars(stmt)).all():
        if canonical_location(row.location) == target:
            return row
    return None


async def list_open(s: AsyncSession, session_id: str) -> list[Finding]:
    stmt = (select(Finding)
            .where(Finding.session_id == session_id, Finding.status != "dismissed")
            .order_by(Finding.created_at.asc()))
    return list((await s.scalars(stmt)).all())


def default_host(targets) -> str:
    from ..finding_match import split_location

    hosts = {split_location(canonical_location(str(t)))[0] for t in targets or [] if str(t).strip()}
    hosts.discard("")
    return hosts.pop() if len(hosts) == 1 else ""


def find_match(rows: list[Finding], title: str, location: str, cwe, default: str = "") -> Finding | None:
    from ..finding_match import candidate, matches

    new = candidate(title, canonical_location(location), cwe, default)
    for row in rows:
        if matches(new, candidate(row.title, canonical_location(row.location), row.cwe, default)):
            return row
    return None


_RESTATES = re.compile(r"duplicat|consolidat|restat|roll[\s-]*up|summar|same (?:issue|finding|weakness) as|"
                       r"already (?:recorded|reported)|combin", re.I)


def rollup_of(rows: list[Finding], title: str, location: str, text: str, cwe=None, default: str = "") -> list[str]:
    from ..finding_match import candidate, covers, title_families

    by_id = {row.id: row for row in rows}
    cited = [fid for fid in dict.fromkeys(re.findall(r"\bRC-[0-9a-f]{8}\b", text or "")) if fid in by_id]
    if len(cited) >= 2:
        new = candidate(title, canonical_location(location), cwe, default)
        restated = all(new.families & candidate(by_id[f].title, canonical_location(by_id[f].location),
                                                       by_id[f].cwe, default).families
                       for f in cited) and bool(new.families)
        if restated or _RESTATES.search(text or ""):
            return cited
    names = title_families(title)
    if len(names) < 3:
        return []
    where = candidate(title, canonical_location(location), None, default).location
    covered: list[str] = []
    for name in names:
        hit = next((row for row in rows
                    if covers(name, where, candidate(row.title, canonical_location(row.location), row.cwe,
                                                     default))), None)
        if hit is None:
            return []
        if hit.id not in covered:
            covered.append(hit.id)
    return covered


MAX_REFERENCES = 10


def normalize_references(value) -> list[str]:
    """Coerce a string or list of references into a deduped list of non-empty strings."""
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = []
    out: list[str] = []
    for item in items:
        ref = str(item).strip() if item is not None else ""
        if ref and ref not in out:
            out.append(ref)
    return out[:MAX_REFERENCES]


async def create(s: AsyncSession, data: dict) -> Finding:
    from ..cwe import normalize_cwe_id

    # Normalize CWE citation if present
    processed_data = {}
    for k, v in data.items():
        if k not in ("id", "created_at"):
            if k == "cwe" and v is not None:
                normalized = normalize_cwe_id(v)
                # Store normalized form if parseable, its string form otherwise
                processed_data[k] = normalized if normalized else str(v)
            elif k == "references":
                processed_data[k] = normalize_references(v)
            elif k == "cvss_vector":
                processed_data[k] = (str(v).strip() or None) if v else None
            else:
                processed_data[k] = v

    row = Finding(
        id=data.get("id") or ids.new_id("RC"), created_at=data.get("created_at") or ids.now_iso(), **processed_data
    )
    s.add(row)
    await s.flush()
    return row


async def existing(s: AsyncSession, session_id: str, title: str, location: str) -> Finding | None:
    q = (
        select(Finding)
        .where(Finding.session_id == session_id, Finding.title == title, Finding.location == location)
        .order_by((Finding.status == "dismissed").asc(), Finding.created_at.asc())
        .limit(1)
    )
    return await s.scalar(q)


async def exists(s: AsyncSession, session_id: str, title: str, location: str) -> bool:
    q = (
        select(Finding.id)
        .where(Finding.session_id == session_id, Finding.title == title, Finding.location == location)
        .limit(1)
    )
    return (await s.scalar(q)) is not None


async def set_status(s: AsyncSession, fid: str, status: str) -> Finding | None:
    """Set a finding's triage status. Returns None if the finding is missing.
    Raises ValueError on an unknown status."""
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status}")
    row = await s.get(Finding, fid)
    if row:
        row.status = status
        await s.flush()
    return row


async def verify(s: AsyncSession, fid: str) -> Finding | None:
    return await set_status(s, fid, "verified")


VALID_RETEST_STATUSES = ("reproducible", "fixed", "inconclusive")


async def set_retest(s: AsyncSession, fid: str, status: str, evidence: str) -> Finding | None:
    if status not in VALID_RETEST_STATUSES:
        raise ValueError(f"invalid retest status: {status}")
    row = await s.get(Finding, fid)
    if row:
        row.retest_status = status
        row.retest_evidence = evidence
        row.retest_at = ids.now_iso()
        await s.flush()
    return row


async def merge(s: AsyncSession, primary_id: str, duplicate_ids: list[str]) -> Finding | None:
    """Fold duplicates into a primary finding by dismissing them. The primary is
    kept as the canonical record. Only duplicates in the primary's session are
    touched, and the primary itself is never dismissed. Returns the primary, or
    None if it is missing."""
    primary = await s.get(Finding, primary_id)
    if primary is None:
        return None
    for dup_id in duplicate_ids:
        if dup_id == primary_id:
            continue
        dup = await s.get(Finding, dup_id)
        if dup is not None and dup.session_id == primary.session_id:
            dup.status = "dismissed"
    await s.flush()
    return primary


async def list_invalid_cwe(s: AsyncSession, session_id: str) -> list[Finding]:
    """Return findings from a session whose CWE citation is invalid.

    A citation that parses but is unknown or deprecated is considered invalid.
    A finding with no citation at all is NOT invalid.

    Args:
        s: The database session.
        session_id: The session to search.

    Returns:
        List of findings with invalid CWE citations.
    """
    from ..cwe import validate_cwe

    findings = await list_for_session(s, session_id)
    invalid = []
    for f in findings:
        if f.cwe:
            verdict = validate_cwe(f.cwe)
            if verdict.valid is False:
                invalid.append(f)
    return invalid
