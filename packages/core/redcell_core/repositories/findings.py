from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import cvss as cvss_utils
from ..models import Agent, Decision, Finding
from . import finding_history as finding_history_repo
from . import ids

_HOST_ALIASES = {"localhost", "127.0.0.1", "::1", "[::1]"}
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://")
_AUTHORITY_RE = re.compile(r"[^/?#]*")


def _canonical_host(authority: str) -> str:
    if authority.startswith("["):
        end = authority.find("]")
        host, port = (authority[: end + 1], authority[end + 1:]) if end != -1 else (authority, "")
    elif authority in _HOST_ALIASES:
        host, port = authority, ""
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
    authority = _AUTHORITY_RE.match(s).group()
    return _canonical_host(authority) + s[len(authority):]

# Triage states an operator can set. "candidate" is the default an agent records
# under; "verified" is confirmed; "dismissed" is a false positive or duplicate
# and is excluded from generated reports. "fixed" and "accepted_risk" remain
# distinct from "dismissed".
VALID_STATUSES = ("candidate", "verified", "dismissed", "inconclusive", "fixed", "accepted_risk")
CLOSED_STATUSES = ("dismissed", "fixed", "accepted_risk")

EDITABLE_FIELDS = (
    "title",
    "severity",
    "cvss",
    "cvss_vector",
    "cwe",
    "references",
    "location",
    "description",
    "remediation",
)

_CREATED_FIELDS = (*EDITABLE_FIELDS, "status")


def validate_title(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("title must not be empty")
    return value.strip()


def _validate_optional_text(field: str, value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    return value


def diff_changes(before: dict[str, object], after: dict[str, object]) -> dict[str, dict[str, object]]:
    return {
        k: {"from": before[k], "to": after[k]}
        for k in after
        if before.get(k) != after[k]
    }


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


async def create(s: AsyncSession, data: dict, *, actor: str | None = None) -> Finding:
    from ..cwe import normalize_cwe_id

    clean_actor = finding_history_repo.clean_actor(actor) if actor is not None else None

    # Normalize CWE citation if present
    processed_data: dict = {}
    for k, v in data.items():
        if k in ("id", "created_at"):
            continue
        if k == "cwe" and v is not None:
            text = str(v).strip()
            if not text:
                processed_data[k] = None
            else:
                normalized = normalize_cwe_id(text)
                # Store normalized form if parseable, its string form otherwise
                processed_data[k] = normalized if normalized else text
        elif k == "references":
            processed_data[k] = normalize_references(v)
        elif k == "cvss_vector":
            if clean_actor is not None:
                processed_data[k] = cvss_utils.normalize_vector(v)
            else:
                processed_data[k] = (str(v).strip() or None) if v else None
        else:
            processed_data[k] = v

    if clean_actor is not None:
        processed_data["title"] = validate_title(processed_data.get("title"))
        processed_data["severity"] = cvss_utils.validate_severity(processed_data.get("severity"))
        status = processed_data.get("status", "candidate")
        if status not in VALID_STATUSES:
            raise ValueError(f"invalid status: {status}")
        processed_data["status"] = status
        vec = processed_data.get("cvss_vector")
        raw_cvss = processed_data.get("cvss")
        if raw_cvss is not None:
            validated_cvss = cvss_utils.validate_cvss(raw_cvss)
        else:
            validated_cvss = None
        if vec is not None:
            computed = cvss_utils.base_score(vec)
            processed_data["cvss"] = computed if computed is not None else 0.0
        elif validated_cvss is not None:
            processed_data["cvss"] = validated_cvss
        else:
            processed_data["cvss"] = cvss_utils.DEFAULT_SCORE[processed_data["severity"]]
        loc = processed_data.get("location", "")
        if not isinstance(loc, str):
            raise ValueError("location must be a string")
        processed_data["location"] = loc.strip()
        if "description" in processed_data:
            processed_data["description"] = _validate_optional_text("description", processed_data["description"])
        if "remediation" in processed_data:
            processed_data["remediation"] = _validate_optional_text("remediation", processed_data["remediation"])
        processed_data["created_by"] = clean_actor

    row = Finding(
        id=data.get("id") or ids.new_id("RC"), created_at=data.get("created_at") or ids.now_iso(), **processed_data
    )
    s.add(row)
    await s.flush()

    if clean_actor is not None:
        changes = {
            field: {"from": None, "to": getattr(row, field)}
            for field in _CREATED_FIELDS
            if getattr(row, field) is not None and getattr(row, field) != []
        }
        await finding_history_repo.insert(
            s,
            finding_id=row.id,
            session_id=row.session_id,
            action="created",
            actor=clean_actor,
            changes=changes,
        )
    return row


async def update(s: AsyncSession, fid: str, data: dict, *, actor: str) -> Finding | None:
    """Apply a partial update to an existing finding and append an audit record
    when at least one field actually changes. Returns None if the finding is
    missing. Raises ValueError for invalid values or non-editable fields."""
    from ..cwe import normalize_cwe_id

    clean_actor = finding_history_repo.clean_actor(actor)
    unexpected = set(data) - set(EDITABLE_FIELDS)
    if unexpected:
        raise ValueError(f"fields cannot be edited: {', '.join(sorted(unexpected))}")

    row = await lock(s, fid)
    if row is None:
        return None

    processed: dict[str, object] = {}
    if "title" in data:
        processed["title"] = validate_title(data["title"])
    if "severity" in data:
        processed["severity"] = cvss_utils.validate_severity(data["severity"])
    if "cvss" in data:
        processed["cvss"] = cvss_utils.validate_cvss(data["cvss"])
    if "cvss_vector" in data:
        vec = cvss_utils.normalize_vector(data["cvss_vector"])
        processed["cvss_vector"] = vec
        if vec is not None:
            computed = cvss_utils.base_score(vec)
            if computed is not None:
                processed["cvss"] = computed
    elif "cvss" in processed:
        scored = cvss_utils.base_score(row.cvss_vector)
        if scored is not None and processed["cvss"] != scored:
            raise ValueError("the score comes from the CVSS vector, so change or clear the vector to set another score")
    if "cwe" in data:
        raw_cwe = data["cwe"]
        if raw_cwe is None:
            processed["cwe"] = None
        else:
            text = str(raw_cwe).strip()
            if not text:
                processed["cwe"] = None
            else:
                normalized = normalize_cwe_id(text)
                processed["cwe"] = normalized if normalized else text
    if "references" in data:
        processed["references"] = normalize_references(data["references"])
    if "location" in data:
        loc = data["location"]
        if not isinstance(loc, str):
            raise ValueError("location must be a string")
        processed["location"] = loc.strip()
    if "description" in data:
        processed["description"] = _validate_optional_text("description", data["description"])
    if "remediation" in data:
        processed["remediation"] = _validate_optional_text("remediation", data["remediation"])

    before = {k: getattr(row, k) for k in processed}
    changes = diff_changes(before, processed)
    if not changes:
        return row

    for k, v in processed.items():
        setattr(row, k, v)
    row.updated_at = ids.now_iso()
    await s.flush()
    await finding_history_repo.insert(
        s,
        finding_id=row.id,
        session_id=row.session_id,
        action="edited",
        actor=clean_actor,
        changes=changes,
    )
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


async def set_status(s: AsyncSession, fid: str, status: str, *, actor: str | None = None) -> Finding | None:
    """Set a finding's triage status. Returns None if the finding is missing.
    Raises ValueError on an unknown status. When actor is provided and the
    status changes, updates updated_at and records a status_changed audit entry."""
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status}")
    clean_actor = finding_history_repo.clean_actor(actor) if actor is not None else None
    row = await lock(s, fid)
    if row and row.status != status:
        old_status = row.status
        row.status = status
        if clean_actor is not None:
            row.updated_at = ids.now_iso()
            await s.flush()
            await finding_history_repo.insert(
                s,
                finding_id=row.id,
                session_id=row.session_id,
                action="status_changed",
                actor=clean_actor,
                changes={"status": {"from": old_status, "to": status}},
            )
        else:
            await s.flush()
    return row


async def verify(s: AsyncSession, fid: str, *, actor: str | None = None) -> Finding | None:
    return await set_status(s, fid, "verified", actor=actor)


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


async def merge(
    s: AsyncSession,
    primary_id: str,
    duplicate_ids: list[str],
    *,
    actor: str | None = None,
) -> Finding | None:
    """Fold duplicates into a primary finding by dismissing them. The primary is
    kept as the canonical record. Only duplicates in the primary's session are
    touched, and the primary itself is never dismissed. Returns the primary, or
    None if it is missing."""
    clean_actor = finding_history_repo.clean_actor(actor) if actor is not None else None
    primary = await s.get(Finding, primary_id)
    if primary is None:
        return None
    changed: list[tuple[Finding, str]] = []
    for dup_id in sorted(dict.fromkeys(duplicate_ids)):
        if dup_id == primary_id:
            continue
        dup = await lock(s, dup_id)
        if dup is not None and dup.session_id == primary.session_id and dup.status != "dismissed":
            changed.append((dup, dup.status))
            dup.status = "dismissed"
            if clean_actor is not None:
                dup.updated_at = ids.now_iso()
    await s.flush()
    if clean_actor is not None:
        for dup, old_status in changed:
            await finding_history_repo.insert(
                s,
                finding_id=dup.id,
                session_id=dup.session_id,
                action="status_changed",
                actor=clean_actor,
                changes={"status": {"from": old_status, "to": "dismissed"}},
            )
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
