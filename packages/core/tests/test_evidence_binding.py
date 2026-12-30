"""A finding is linked to the requests its own agent made for it."""

import asyncio
from types import SimpleNamespace

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine import context_window
from redcell_core.engine.run.evidence import matching
from redcell_core.engine.runner import LiveRunner
from redcell_core.models import Finding, ProxyEntry
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import ids
from redcell_core.repositories import proxy_entries as proxy_repo
from sqlalchemy import delete

HOST = "http://10.0.0.5:5000"


def _sent(url, method="GET", body=None, response=None):
    return SimpleNamespace(url=url, method=method, request_body=body, response_body=response)


@pytest.mark.parametrize("title,location,url,body", [
    ("SQL injection", "http://10.0.0.5:5000/items?id=1", f"{HOST}/items?id=1'", None),
    ("SQL injection", "10.0.0.5:5000/items?id=1", f"{HOST}/items/?id=2", None),
    ("SQL injection", "10.0.0.5/items", f"{HOST}/items?id=2", None),
    ("SQL injection", "/items", f"{HOST}/items?id=2", None),
    ("SQL injection in id parameter", "GET /items", f"{HOST}/items?id=2", None),
    ("SQL injection", "/items (`id` parameter)", f"{HOST}/items?id=2", None),
    ("SQL injection in `user` parameter", "/login", f"{HOST}/login", "user=a'&pw=b"),
    ("NoSQL injection in 'user' parameter", "/login", f"{HOST}/login", '{"user": {"$ne": 1}}'),
    ("Missing headers", HOST, f"{HOST}/", None),
    ("Missing headers", f"{HOST}/login, {HOST}/register", f"{HOST}/login", None),
    ("Missing headers", f"{HOST}/login; {HOST}/register", f"{HOST}/login", None),
    ("Missing headers", f"{HOST}/login, {HOST}/register?id=1", f"{HOST}/login", None),
    ("Missing headers", "/login, 10.0.0.5:5000/register?id=1", f"{HOST}/login", None),
    ("Missing headers", "http://t.lab/login, http://t.lab/item?id=1", "http://t.lab/login", None),
    ("Missing headers", "/login, t.lab?id=1", f"{HOST}/login", None),
    ("Missing headers", f"{HOST}/a,b", f"{HOST}/a,b", None),
])
def test_requests_that_show_the_finding(title, location, url, body):
    entry = _sent(url, "POST" if body else "GET", body)
    assert matching([entry], title, location, "10.0.0.5:5000") == [entry]


@pytest.mark.parametrize("title,location,url", [
    ("SQL injection", f"{HOST}/items?id=1", f"{HOST}/robots.txt"),
    ("SQL injection", f"{HOST}/items?id=1", f"{HOST}/items?page=1"),
    ("SQL injection in sort parameter", f"{HOST}/items?q=1&sort=1", f"{HOST}/items?q=1"),
    ("SQL injection in id parameter", f"{HOST}/items", f"{HOST}/items"),
    ("SQL injection", "/items ?id=", f"{HOST}/items"),
    ("SQL injection", "/items (?id=)", f"{HOST}/items"),
    ("SQL injection", "/items query:?id=", f"{HOST}/items"),
    ("SQL injection", f"{HOST}/items", "http://10.0.0.50:5000/items"),
    ("SQL injection", f"{HOST}/items", "http://10.0.0.5:8080/items"),
    ("Hard coded key", "src/app.py:12", f"{HOST}/src/app.py"),
    ("Missing headers", HOST, f"{HOST}/robots.txt"),
    ("Anything", "", f"{HOST}/"),
    ("Missing headers", f"{HOST}/a,b", f"{HOST}/a"),
    ("Missing headers", f"{HOST}/login, {HOST}/register", f"{HOST}/register"),
])
def test_requests_that_do_not(title, location, url):
    assert matching([_sent(url)], title, location, "10.0.0.5:5000") == []


def test_a_path_alone_needs_one_known_host():
    assert matching([_sent(f"{HOST}/items")], "x", "/items") == []


def test_the_request_with_the_named_parameter_comes_first():
    plain, named = _sent(f"{HOST}/items?q=1"), _sent(f"{HOST}/items?q=1&sort=2")
    assert matching([plain, named], "Slow `sort` parameter and q", f"{HOST}/items?q=1") == [named, plain]


def test_a_port_scan_shows_a_service_but_not_a_page():
    scan = _sent("10.0.0.5", "NMAP_SCAN", response='{"ports": [{"port": 6379}]}')
    assert matching([scan], "Redis without a password", "10.0.0.5:6379") == [scan]
    assert matching([scan], "Open database", "10.0.0.5:5432") == []
    assert matching([scan], "SQL injection", f"{HOST}/items") == []


@pytest.fixture
async def runner():
    r = LiveRunner(Bus("redis://127.0.0.1:1"), ids.new_id("run"))
    await r.bus.connect()
    r.session_id, r.targets, r.kind = ids.new_id("ses"), [HOST], "network"
    yield r
    async with session_scope() as s:
        await s.execute(delete(Finding).where(Finding.session_id == r.session_id))
        await s.execute(delete(ProxyEntry).where(ProxyEntry.session_id == r.session_id))


def _as_agent(agent_id, *steps):
    async def go():
        context_window.agent_meter.set(context_window.AgentMeter(agent_id=agent_id, name=agent_id, role="executor"))
        return [await step() for step in steps]

    return asyncio.create_task(go())


def _curl(r, url, output):
    return lambda: r._capture_traffic("run_command", {"command": f"curl -s '{url}'"}, {"output": output})


def _record(r, location=f"{HOST}/items?id=1", title="SQL injection"):
    return lambda: r._record_finding({"title": title, "severity": "high", "location": location})


async def _finding(r, fid):
    async with session_scope() as s:
        row = await findings_repo.get(s, fid)
        return row, [e.url for e in await proxy_repo.for_finding(s, fid)]


async def test_another_agents_request_is_never_the_evidence(runner):
    await _as_agent("ag-sql", _curl(runner, f"{HOST}/items?id=1%27", "SQL syntax error"))
    await _as_agent("ag-recon", _curl(runner, f"{HOST}/items?id=7", "item 7"),
                    _curl(runner, f"{HOST}/robots.txt", "Disallow: /"))
    [out] = await _as_agent("ag-sql", _record(runner))
    row, linked = await _finding(runner, out["id"])
    assert linked == [f"{HOST}/items?id=1%27"]
    assert row.evidence_request == f"{HOST}/items?id=1%27" and row.evidence_response == "SQL syntax error"


async def test_no_good_match_leaves_the_evidence_empty(runner):
    await _as_agent("ag-recon", _curl(runner, f"{HOST}/items?id=7", "item 7"))
    *_, out = await _as_agent("ag-sql", _curl(runner, f"{HOST}/robots.txt", "Disallow: /"), _record(runner))
    row, linked = await _finding(runner, out["id"])
    assert linked == [] and row.evidence_request is None and row.evidence_response is None


async def test_a_location_without_a_scheme_finds_its_request(runner):
    *_, out = await _as_agent("ag-sql", _curl(runner, f"{HOST}/items?id=1%27", "SQL syntax error"),
                              _record(runner, "10.0.0.5:5000/items?id=1"))
    assert (await _finding(runner, out["id"]))[1] == [f"{HOST}/items?id=1%27"]


async def test_the_orchestrator_can_use_what_its_executors_sent(runner):
    await _as_agent("ag-sql", _curl(runner, f"{HOST}/items?id=1%27", "SQL syntax error"),
                    _curl(runner, f"{HOST}/robots.txt", "Disallow: /"))
    out = await _record(runner)()
    assert (await _finding(runner, out["id"]))[1] == [f"{HOST}/items?id=1%27"]
