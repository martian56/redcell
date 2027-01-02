"""Unit tests verifying GET /sessions batches SQL and Redis lookups in constant queries."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from app.deps import ListParams
from app.routers import resources
from redcell_core import steer
from redcell_core.repositories import (
    interceptions as interceptions_repo,
)
from redcell_core.repositories import (
    runs as runs_repo,
)
from redcell_core.repositories import (
    session_servers as session_servers_repo,
)
from redcell_core.repositories import (
    sessions as sessions_repo,
)
from sqlalchemy.dialects import postgresql

EXPECTED_CAMEL_KEYS = {
    "id",
    "name",
    "client",
    "kind",
    "source",
    "scope",
    "targets",
    "exclusions",
    "status",
    "roe",
    "brief",
    "createdAt",
    "activeRunId",
    "serverId",
    "proxyId",
    "vpnProfileId",
    "vpnState",
    "provider",
    "model",
    "noiseProfile",
    "interceptionMode",
    "lastActiveAt",
    "findingsCount",
    "severityCounts",
    "servers",
    "runStatus",
    "waitingRunId",
    "waitingForOperator",
}


@dataclass
class _FakeResult:
    rows: list

    def all(self) -> list:
        return list(self.rows)


class _FakeScalarsResult:
    def __init__(self, rows: list):
        self._rows = rows

    def all(self) -> list:
        return list(self._rows)


class _FakeAsyncSession:
    def __init__(
        self,
        *,
        sessions: list[SimpleNamespace],
        activity_rows: list[tuple[str, str]],
        finding_rows: list[tuple[str, str, int]],
        server_rows: list[SimpleNamespace],
        latest_status_rows: list[tuple[str, str]],
        live_run_rows: list[tuple[str, str]],
        interception_rows: list[SimpleNamespace],
    ):
        self.sessions = sessions
        self.activity_rows = activity_rows
        self.finding_rows = finding_rows
        self.server_rows = server_rows
        self.latest_status_rows = latest_status_rows
        self.live_run_rows = live_run_rows
        self.interception_rows = interception_rows
        self.statements: list[str] = []
        self.execute_calls = 0
        self.scalar_calls = 0
        self.scalars_calls = 0

    def _compile(self, stmt) -> str:
        sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        self.statements.append(sql)
        return sql

    async def scalars(self, stmt):
        self.scalars_calls += 1
        sql = self._compile(stmt)
        if "FROM sessions" in sql:
            return _FakeScalarsResult(self.sessions)
        if "FROM session_servers" in sql:
            return _FakeScalarsResult(self.server_rows)
        if "FROM interception_events" in sql:
            return _FakeScalarsResult(self.interception_rows)
        raise AssertionError(f"Unexpected scalars query: {sql}")

    async def execute(self, stmt):
        self.execute_calls += 1
        sql = self._compile(stmt)
        if "FROM findings" in sql:
            return _FakeResult(self.finding_rows)
        if "row_number() OVER" in sql and "FROM runs" in sql:
            return _FakeResult(self.latest_status_rows)
        if "greatest(" in sql and "FROM runs" in sql:
            return _FakeResult(self.activity_rows)
        if "FROM runs" in sql:
            return _FakeResult(self.live_run_rows)
        raise AssertionError(f"Unexpected execute query: {sql}")

    async def scalar(self, stmt):
        self.scalar_calls += 1
        sql = self._compile(stmt)
        raise AssertionError(f"Unexpected scalar query: {sql}")

    @property
    def total_queries(self) -> int:
        return self.execute_calls + self.scalars_calls + self.scalar_calls


class _FakeRedis:
    def __init__(self, awaiting: dict[str, str]):
        self.awaiting = awaiting
        self.mget_calls: list[list[str]] = []

    async def mget(self, keys: list[str]) -> list[str | None]:
        self.mget_calls.append(list(keys))
        return [self.awaiting.get(k) for k in keys]


def _make_session_row(idx: int, *, active_run_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=f"ses-{idx:03d}",
        name=f"Session {idx}",
        client=f"Client {idx}",
        kind="network",
        source=None,
        scope=["*.example.com"],
        targets=["https://example.com"],
        exclusions=[],
        status="active",
        roe=None,
        brief=None,
        created_at=f"2026-12-{max(1, 28 - (idx % 20)):02d}T00:00:00+00:00",
        active_run_id=active_run_id,
        server_id=f"srv-{idx}",
        proxy_id=None,
        vpn_profile_id=None,
        vpn_state=None,
        provider="example",
        model="test-model",
        noise_profile="balanced",
        interception_mode="supervised",
    )


def _build_fixture(count: int):
    sessions = []
    activity_rows = []
    finding_rows = []
    server_rows = []
    latest_status_rows = []
    live_run_rows = []
    interception_rows = []
    awaiting = {}

    for i in range(count):
        sid = f"ses-{i:03d}"
        primary_run = f"run-{i:03d}-a"
        secondary_run = f"run-{i:03d}-b"
        row = _make_session_row(i, active_run_id=primary_run if i % 2 == 0 else f"run-{i:03d}-done")
        sessions.append(row)
        if i % 3 != 0:
            activity_rows.append((sid, f"2026-12-30T{i % 24:02d}:00:00+00:00"))
        finding_rows.extend([
            (sid, "high", i + 1),
            (sid, "low", 2),
        ])
        if i == 0:
            finding_rows.append((sid, "custom", 1))
        server_rows.extend([
            SimpleNamespace(session_id=sid, server_id=f"srv-{i}-exec", role="execution"),
            SimpleNamespace(session_id=sid, server_id=f"srv-{i}-pivot", role="pivot"),
        ])
        latest_status_rows.append((sid, "running"))
        live_run_rows.append((sid, primary_run))
        live_run_rows.append((sid, secondary_run))
        if i % 2 == 0:
            awaiting[f"awaiting:{primary_run}"] = (
                f'{{"messageId": "msg-{i}", "askedAt": "2026-12-30T12:00:00+00:00", "question": "Proceed {i}?"}}'
            )
            interception_rows.append(
                SimpleNamespace(
                    id=f"ie-{i}-1",
                    run_id=primary_run,
                    tool_name="shell_exec",
                    created_at="2026-12-30T12:01:00+00:00",
                )
            )
        else:
            interception_rows.extend([
                SimpleNamespace(
                    id=f"ie-{i}-1",
                    run_id=secondary_run,
                    tool_name="nmap_scan",
                    created_at="2026-12-30T12:01:00+00:00",
                ),
                SimpleNamespace(
                    id=f"ie-{i}-2",
                    run_id=secondary_run,
                    tool_name="nmap_scan",
                    created_at="2026-12-30T12:02:00+00:00",
                ),
            ])

    return (
        _FakeAsyncSession(
            sessions=sessions,
            activity_rows=activity_rows,
            finding_rows=finding_rows,
            server_rows=server_rows,
            latest_status_rows=latest_status_rows,
            live_run_rows=live_run_rows,
            interception_rows=interception_rows,
        ),
        _FakeRedis(awaiting),
    )


@pytest.mark.asyncio
async def test_list_sessions_query_count_is_constant_and_preserves_schema_and_order(monkeypatch):
    small_db, small_redis = _build_fixture(2)
    monkeypatch.setattr(steer, "_r", small_redis)
    small_out = await resources.list_sessions(s=small_db, p=ListParams(), status=None, kind=None)

    large_db, large_redis = _build_fixture(20)
    monkeypatch.setattr(steer, "_r", large_redis)
    large_out = await resources.list_sessions(s=large_db, p=ListParams(), status=None, kind=None)

    assert small_db.total_queries == 7
    assert large_db.total_queries == 7
    assert len(small_redis.mget_calls) == 1
    assert len(large_redis.mget_calls) == 1
    assert len(small_redis.mget_calls[0]) == 4
    assert len(large_redis.mget_calls[0]) == 40

    assert [s.id for s in large_out] == [f"ses-{i:03d}" for i in range(20)]
    assert any("GROUP BY findings.session_id, findings.severity" in q for q in large_db.statements)
    assert any("PARTITION BY runs.session_id" in q for q in large_db.statements)
    assert any("ORDER BY session_servers.session_id, session_servers.role, session_servers.created_at" in q for q in large_db.statements)
    for item in large_out:
        dumped = item.model_dump(by_alias=True)
        assert set(dumped.keys()) == EXPECTED_CAMEL_KEYS

    first = small_out[0]
    assert first.last_active_at == first.created_at
    assert first.findings_count == 4
    assert first.severity_counts == {"critical": 0, "high": 1, "medium": 0, "low": 2, "info": 0}
    assert [(sv.server_id, sv.role) for sv in first.servers] == [
        ("srv-0-exec", "execution"),
        ("srv-0-pivot", "pivot"),
    ]
    assert first.run_status == "running"
    assert first.waiting_run_id == "run-000-a"
    assert first.waiting_for_operator is not None
    assert first.waiting_for_operator.kind == "question"
    assert first.waiting_for_operator.message_id == "msg-0"
    assert first.waiting_for_operator.question == "Proceed 0?"
    assert first.waiting_for_operator.pending_count == 1

    second = small_out[1]
    assert second.last_active_at == "2026-12-30T01:00:00+00:00"
    assert second.findings_count == 4
    assert second.severity_counts == {"critical": 0, "high": 2, "medium": 0, "low": 2, "info": 0}
    assert second.waiting_run_id == "run-001-b"
    assert second.waiting_for_operator is not None
    assert second.waiting_for_operator.kind == "approval"
    assert second.waiting_for_operator.event_id == "ie-1-1"
    assert second.waiting_for_operator.tool_name == "nmap_scan"
    assert second.waiting_for_operator.pending_count == 2


@pytest.mark.asyncio
async def test_list_sessions_empty_runs_only_list_query(monkeypatch):
    fake_db = _FakeAsyncSession(
        sessions=[],
        activity_rows=[],
        finding_rows=[],
        server_rows=[],
        latest_status_rows=[],
        live_run_rows=[],
        interception_rows=[],
    )
    fake_redis = _FakeRedis({})
    monkeypatch.setattr(steer, "_r", fake_redis)

    out = await resources.list_sessions(s=fake_db, p=ListParams(q="none", limit=10, offset=5), status="active", kind="network")

    assert out == []
    assert fake_db.total_queries == 1
    assert fake_redis.mget_calls == []
    sql = fake_db.statements[0]
    assert "LIMIT 10" in sql
    assert "OFFSET 5" in sql
    assert "sessions.status = 'active'" in sql
    assert "sessions.kind = 'network'" in sql


@pytest.mark.asyncio
async def test_batched_helpers_short_circuit_on_empty_input():
    fake_db = _FakeAsyncSession(
        sessions=[],
        activity_rows=[],
        finding_rows=[],
        server_rows=[],
        latest_status_rows=[],
        live_run_rows=[],
        interception_rows=[],
    )

    assert await sessions_repo.open_finding_counts(fake_db, []) == ({}, {})
    assert await session_servers_repo.list_for_sessions(fake_db, []) == {}
    assert await runs_repo.latest_statuses(fake_db, []) == {}
    assert await runs_repo.live_ids_for_sessions(fake_db, []) == {}
    assert await interceptions_repo.pending_by_runs(fake_db, []) == {}
    assert fake_db.total_queries == 0


@pytest.mark.asyncio
async def test_session_schemas_without_live_runs_skip_redis_and_interceptions(monkeypatch):
    row_a = _make_session_row(1)
    row_b = _make_session_row(2)
    fake_db = _FakeAsyncSession(
        sessions=[row_a, row_b],
        activity_rows=[],
        finding_rows=[],
        server_rows=[],
        latest_status_rows=[],
        live_run_rows=[],
        interception_rows=[],
    )
    fake_redis = _FakeRedis({})
    monkeypatch.setattr(steer, "_r", fake_redis)

    out = await resources.list_sessions(s=fake_db, p=ListParams(), status=None, kind=None)

    assert len(out) == 2
    assert fake_db.total_queries == 6
    assert fake_redis.mget_calls == []
    assert out[0].severity_counts == {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    assert out[0].severity_counts is not out[1].severity_counts
    assert all(s.findings_count == 0 and s.run_status is None and s.waiting_run_id is None for s in out)
    assert all(s.waiting_for_operator is None and s.servers == [] for s in out)


@pytest.mark.asyncio
async def test_single_session_schema_matches_batched_list_output(monkeypatch):
    batched_db, batched_redis = _build_fixture(2)
    monkeypatch.setattr(steer, "_r", batched_redis)
    listed = await resources.list_sessions(s=batched_db, p=ListParams(), status=None, kind=None)

    target = batched_db.sessions[1]
    single_db = _FakeAsyncSession(
        sessions=[target],
        activity_rows=[("ses-001", "2026-12-30T01:00:00+00:00")],
        finding_rows=[("ses-001", "high", 2), ("ses-001", "low", 2)],
        server_rows=[r for r in batched_db.server_rows if r.session_id == "ses-001"],
        latest_status_rows=[("ses-001", "running")],
        live_run_rows=[r for r in batched_db.live_run_rows if r[0] == "ses-001"],
        interception_rows=[r for r in batched_db.interception_rows if r.run_id.startswith("run-001-")],
    )
    single_redis = _FakeRedis(batched_redis.awaiting)
    monkeypatch.setattr(steer, "_r", single_redis)
    single = await resources._session_schema(single_db, target)

    assert single.model_dump(by_alias=True) == listed[1].model_dump(by_alias=True)
    assert single_db.total_queries == 6
    assert len(single_redis.mget_calls) == 1
