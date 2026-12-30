"""Recording a host that is already known adds what is new to its row."""

import asyncio
from types import SimpleNamespace

import pytest
from redcell_core.bus import Bus
from redcell_core.db import session_scope
from redcell_core.engine.execution import ExecResult, SimBackend
from redcell_core.engine.host_merge import clean_ports, find_host, merge_ports, split_host
from redcell_core.engine.runner import LiveRunner
from redcell_core.models import Host
from redcell_core.repositories import hosts as hosts_repo
from redcell_core.repositories import ids
from redcell_core.schemas import Host as HostSchema
from sqlalchemy import delete


def _xml(ip, ports, *names):
    names = "".join(f'<hostname name="{n}" type="PTR"/>' for n in names)
    opened = "".join(f'<port protocol="tcp" portid="{p}"><state state="open"/>'
                     f'<service name="{s}" product="{v}"/></port>' for p, s, v in ports)
    return (f'<nmaprun><host><status state="up"/><address addr="{ip}" addrtype="ipv4"/>'
            f'<hostnames>{names}</hostnames><ports>{opened}</ports></host></nmaprun>')


class NmapBackend(SimBackend):
    output = ""

    async def run(self, command, on_output=None):
        return ExecResult(exit_code=0, output=self.output)


@pytest.fixture
async def runner():
    bus = Bus("redis://127.0.0.1:1")
    await bus.connect()
    r = LiveRunner(bus, ids.new_id("run"))
    r.session_id, r.scope, r.backend = ids.new_id("ses"), ["*"], NmapBackend()

    async def quiet(*args, **kw):
        return None

    r._event = quiet
    r._scope_block = quiet
    yield r
    async with session_scope() as s:
        await s.execute(delete(Host).where(Host.session_id == r.session_id))


async def _rows(r):
    async with session_scope() as s:
        rows = await hosts_repo.list_for_session(s, r.session_id)
        return {h.host: HostSchema.model_validate(h) for h in rows}


async def _scan(r, target, xml):
    r.backend.output = xml
    return await r._run_nmap({"target": target})


def _ports(row):
    return [(p.port, p.service, p.version or "") for p in row.ports]


async def test_a_scan_fills_in_the_seeded_target_and_a_deeper_one_adds_to_it(runner):
    runner.targets = ["10.0.0.5:5000"]
    await runner._seed_targets()
    await runner._seed_targets()
    await _scan(runner, "10.0.0.5", _xml("10.0.0.5", [(80, "http", "")], "web.internal"))
    await _scan(runner, "10.0.0.5", _xml("10.0.0.5", [(80, "http", "nginx"), (5000, "upnp", "")], "web.internal"))
    await _scan(runner, "10.0.0.5", _xml("10.0.0.5", [(80, "http", "")]))
    rows = await _rows(runner)
    assert list(rows) == ["10.0.0.5"] and rows["10.0.0.5"].source == "target"
    assert _ports(rows["10.0.0.5"]) == [(80, "http", "nginx"), (5000, "upnp", "")]


async def test_a_scan_by_name_keeps_the_name_that_was_scanned(runner):
    runner.targets = ["https://app.acme.com/login"]
    await runner._seed_targets()
    await _scan(runner, "app.acme.com", _xml("203.0.113.7", [(443, "https", "")], "edge-7.cdn.net"))
    rows = await _rows(runner)
    assert list(rows) == ["app.acme.com"] and rows["app.acme.com"].ip == "203.0.113.7"
    await _scan(runner, "203.0.113.7", _xml("203.0.113.7", [(8443, "https-alt", "")], "edge-7.cdn.net"))
    rows = await _rows(runner)
    assert list(rows) == ["app.acme.com"]
    assert [p.port for p in rows["app.acme.com"].ports] == [443, 8443]


async def test_names_on_one_address_stay_separate(runner):
    await runner._record_host({"host": "10.0.0.5"})
    await runner._record_host({"host": "shop.box", "ip": "10.0.0.5"})
    await runner._record_host({"host": "admin.box", "ip": "10.0.0.5"})
    assert set(await _rows(runner)) == {"10.0.0.5", "shop.box", "admin.box"}


async def test_a_network_scan_keeps_every_host(runner):
    xml = _xml("10.0.0.5", [(80, "http", "")], "a.lan").replace("</nmaprun>", "") + _xml(
        "10.0.0.6", [(22, "ssh", "")], "b.lan").replace("<nmaprun>", "")
    await _scan(runner, "10.0.0.0/24", xml)
    assert set(await _rows(runner)) == {"a.lan", "b.lan"}


async def test_a_range_with_one_live_host_is_not_recorded_as_the_range(runner):
    await _scan(runner, "10.0.0.1-20", _xml("10.0.0.5", [(80, "http", "")]))
    assert list(await _rows(runner)) == ["10.0.0.5"]


async def test_the_agent_can_add_ip_ports_and_tech(runner):
    assert await runner._record_host({"host": "App.acme.com", "tech": ["nginx"]}) == {"recorded": True}
    out = await runner._record_host({"host": "app.acme.com:8080", "ip": "203.0.113.7", "tech": ["Nginx", "PHP"]})
    assert out == {"recorded": True, "merged_into": "app.acme.com"}
    assert await runner._record_host({"host": "app.acme.com", "tech": ["php"]}) == {
        "recorded": False, "duplicate": True}
    [row] = (await _rows(runner)).values()
    assert row.ip == "203.0.113.7" and row.tech == ["nginx", "PHP"] and [p.port for p in row.ports] == [8080]


async def test_agents_recording_one_host_together_lose_nothing(runner):
    await asyncio.gather(*(runner._record_host({"host": "10.0.0.9", "ports": [{"port": p, "service": "x"}]})
                           for p in range(1, 7)))
    [row] = (await _rows(runner)).values()
    assert [p.port for p in row.ports] == [1, 2, 3, 4, 5, 6]


def test_a_vague_scan_does_not_overwrite_what_is_known():
    old = [{"port": 8080, "service": "http", "version": "Tomcat 9"}]
    assert merge_ports(old, [{"port": 8080, "service": "http-proxy", "version": ""}]) == old
    assert merge_ports(old, [{"port": 8080, "service": "https", "version": "Tomcat 10"}])[0]["version"] == "Tomcat 10"


def test_odd_ports_are_cleaned():
    assert clean_ports([80, "443", {"port": "22"}, {"service": "x"}, None]) == [
        {"port": 80, "service": ""}, {"port": 443, "service": ""}, {"port": 22, "service": ""}]
    assert clean_ports("80") == []


def test_split_host():
    assert split_host("Web.box:8080") == ("web.box", 8080)
    assert split_host("https://web.box/") == ("web.box", None)
    assert split_host("fe80::1") == ("fe80::1", None)
    assert split_host("10.0.0.0/24") == ("10.0.0.0/24", None)
    assert split_host("web.box/Admin") == ("web.box/Admin", None)
    assert split_host(SimpleNamespace(host="").host) == ("", None)


def _row(host, ip=None):
    return SimpleNamespace(host=host, ip=ip)


def test_an_address_scan_goes_to_the_row_of_that_address_not_to_a_name_on_another():
    named, seeded = _row("shared.lan", "10.0.0.5"), _row("10.0.0.6")
    assert find_host([named, seeded], "shared.lan", "10.0.0.6", by_address=True) is seeded
    assert find_host([named, seeded], "shared.lan", "10.0.0.6") is named
    assert find_host([named], "shared.lan", "10.0.0.5", by_address=True) is named
    assert find_host([named], "shared.lan", "10.0.0.6", by_address=True) is named


def test_a_port_stored_twice_keeps_its_details():
    old = [{"port": 80, "service": "http", "version": "nginx"}, {"port": 80}]
    merged = merge_ports(old, [{"port": 443}])
    assert merged[0] == {"port": 80, "service": "http", "version": "nginx"}
    assert [p["port"] for p in merged] == [80, 443]


def test_a_trailing_dot_in_a_name_is_dropped():
    assert split_host("app.example.")[0] == "app.example"
