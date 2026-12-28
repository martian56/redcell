import pytest
from redcell_core.bus import Bus
from redcell_core.config import settings
from redcell_core.engine import scope
from redcell_core.engine.kinds import get_kind
from redcell_core.engine.runner import LiveRunner


def test_hosts_in_command():
    assert scope.hosts_in_command("curl https://app.example.com/x") == ["app.example.com"]
    assert "10.0.0.5" in scope.hosts_in_command("nmap 10.0.0.5 -p80")
    assert scope.hosts_in_command("id; ls -la") == []
    assert scope.hosts_in_command("curl http://user@t.example.com:8080/") == ["t.example.com"]


def test_hosts_in_command_bare_hostname_and_ipv6():
    # bare hostnames (the natural form) are now extracted, not just URLs/IPv4
    assert scope.hosts_in_command("nmap -sV evil.com") == ["evil.com"]
    assert scope.hosts_in_command("sqlmap -u https://t.acme.io/s --batch") == ["t.acme.io"]
    assert "fe80::1" in scope.hosts_in_command("ping fe80::1")
    assert scope.hosts_in_command("curl http://[2001:db8::1]:8080/") == ["2001:db8::1"]


def test_hosts_in_command_keeps_bracketed_hosts_after_userinfo():
    assert scope.hosts_in_command("curl http://x@[1-3].evil.com/") != []
    assert scope.hosts_in_command("curl http://x@[evil.com]:80/") == ["evil.com"]


def test_encoded_ipv4_is_scoped():
    # integer-encoded IPv4 (2130706433 == 127.0.0.1) is extracted and canonicalised
    assert scope.hosts_in_command("curl http://2130706433/") == ["2130706433"]
    assert scope.in_scope("2130706433", ["*.example.com"]) is False
    assert scope.in_scope("2130706433", ["127.0.0.0/8"]) is True
    assert scope.in_scope("0x7f000001", ["127.0.0.0/8"]) is True


def test_hosts_in_command_ignores_filenames_and_times():
    assert scope.hosts_in_command("python app.py --config config.json") == []
    assert scope.hosts_in_command("cat /etc/passwd && ls src/main.py") == []
    assert scope.hosts_in_command("grep 12:30:45 app.log") == []
    assert scope.hosts_in_command("echo hi > out.txt") == []


def test_hosts_in_command_ignores_dotted_code_tokens():
    assert scope.hosts_in_command('python3 -c "page.evaluate(1)"') == []
    assert scope.hosts_in_command('python3 -c "json.load(f)"') == []
    assert scope.hosts_in_command("import os; os.path") == []
    assert scope.hosts_in_command("subprocess.run(['id'])") == []
    assert scope.hosts_in_command("requests.get('http://t.co/')") == ["t.co"]
    assert scope.hosts_in_command("socket.connect(('evil.com', 80))") == ["evil.com"]
    assert scope.hosts_in_command("driver.get('http://target.io')") == ["target.io"]
    assert scope.hosts_in_command("response.text; curl evil.com") == ["evil.com"]


def test_hosts_in_command_ignores_sqlite_attributes():
    assert scope.hosts_in_command('python3 -c "import sqlite3; con.row_factory = sqlite3.Row"') == []
    assert scope.hosts_in_command("cur.fetchone; cur.fetchall; con.commit") == []
    assert scope.hosts_in_command("print(cur.rowcount, cur.lastrowid)") == []
    assert scope.hosts_in_command("sqlite3.connect('x'); curl evil.com") == ["evil.com"]


def _make_runner(scope_list, kind="network", llm_verdict="BLOCK"):
    r = LiveRunner(bus=Bus(settings.redis_url), run_id="x")

    async def _noop(*a, **k):
        return None

    r._event = _noop
    r.scope = scope_list
    r._kindspec = get_kind(kind)

    class _FakeLlm:
        async def complete(self, messages, **kw):
            return {"content": llm_verdict, "usage_tokens": 0, "cost": 0}

    r.llm = _FakeLlm()
    return r


@pytest.mark.asyncio
async def test_command_scope_block_offensive_kind():
    r = _make_runner(["*.example.com"], llm_verdict="BLOCK")
    assert await r._command_scope_block("id") is None
    assert await r._command_scope_block("curl https://app.example.com") is None
    assert await r._command_scope_block("curl https://raw.githubusercontent.com/o/r/x.sh") is None
    blk = await r._command_scope_block("sqlmap -u https://evil.com --batch")
    assert blk and "out-of-scope" in blk["error"]


@pytest.mark.asyncio
async def test_command_scope_block_llm_allows_recon_tools():
    r = _make_runner(["*.example.com"], llm_verdict="ALLOW")
    assert await r._command_scope_block("curl 'https://crt.sh/?q=%25.example.com&output=json'") is None
    assert await r._command_scope_block("curl https://api.shodan.io/shodan/host/1.2.3.4") is None
    assert await r._command_scope_block("curl https://urlscan.io/api/v1/search/?q=example.com") is None


@pytest.mark.asyncio
async def test_command_scope_block_llm_blocks_real_attack():
    r = _make_runner(["*.example.com"], llm_verdict="BLOCK")
    blk = await r._command_scope_block("nmap -sV evil.com")
    assert blk and "out-of-scope" in blk["error"]


@pytest.mark.asyncio
async def test_command_scope_block_passive_and_empty_scope():
    r = _make_runner(["*.example.com"], kind="osint")
    assert await r._command_scope_block("curl https://evil.com") is None
    r._kindspec = get_kind("network")
    r.scope = []
    assert await r._command_scope_block("curl https://evil.com") is None


def test_ranges_in_a_command_are_returned_whole():
    assert "10.0.0.0/8" in scope.hosts_in_command("nmap -sS 10.0.0.0/8")
    assert "10.0.0.1-254" in scope.hosts_in_command("nmap -sn 10.0.0.1-254")
    assert "10.0.0.1-10.0.0.9" in scope.hosts_in_command("hydra -M x 10.0.0.1-10.0.0.9")
    assert "2001:db8::/32" in scope.hosts_in_command("nmap -6 2001:db8::/32")
    assert "10.0.0.*" in scope.hosts_in_command("nmap 10.0.0.*")


def test_a_wide_range_in_a_command_is_out_of_scope():
    allowed = ["10.0.0.0/25"]
    assert [h for h in scope.hosts_in_command("nmap 10.0.0.0/8") if not scope.in_scope(h, allowed)] == ["10.0.0.0/8"]
    assert [h for h in scope.hosts_in_command("nmap 10.0.0.0/26") if not scope.in_scope(h, allowed)] == []
    assert [h for h in scope.hosts_in_command("nmap 10.0.0.1-254") if not scope.in_scope(h, allowed)] == ["10.0.0.1-254"]


def test_a_url_path_that_looks_like_a_prefix_is_not_a_range():
    assert scope.hosts_in_command("curl http://10.0.0.5/24/x") == ["10.0.0.5"]
    assert scope.hosts_in_command("curl http://10.0.0.5/24") == ["10.0.0.5"]


def test_an_address_written_as_one_integer_is_found():
    assert scope.hosts_in_command("nmap -p- 3405803797") == ["203.0.113.21"]
    assert scope.hosts_in_command("ping -c1 0xcb007115") == ["203.0.113.21"]
    assert scope.hosts_in_command("ssh root@3405803797") == ["203.0.113.21"]
    assert scope.hosts_in_command("sleep 1; nmap 3405803797") == ["203.0.113.21"]
    assert not scope.in_scope("203.0.113.21", ["*.acme-corp.io"])


def test_an_address_with_hex_parts_is_found_and_refused():
    assert scope.hosts_in_command("ping 0xcb.0.113.21") == ["0xcb.0.113.21"]
    assert not scope.in_scope("0xcb.0.113.21", ["203.0.113.0/24"])


def test_plain_numbers_are_not_taken_for_addresses():
    for command in (
        "head -c 20000000 dump.bin",
        "date -d @1767000000",
        "dd if=/dev/zero of=f bs=16777216 count=1",
        "curl -d id=12345678 http://a.example.org/users/12345678",
        "nmap -p 1-1000,8080 10.0.0.5",
        "python3 -c 'print(1.5)'",
        "sudo timeout 30 grep 3405803797 access.log",
        "kill 12345678",
        "curl --max-filesize 20000000 http://a.example.org",
        "nmap --min-rate 20000000 10.0.0.5",
        "python3 -c 'print(20000000)'",
        "python3 -c 'print( 20000000)'",
        "curl --retry 20000000 --retry-delay 20000000 http://a.example.org",
    ):
        assert all(h in ("a.example.org", "10.0.0.5") for h in scope.hosts_in_command(command)), command


def test_an_open_ended_range_in_a_command_is_returned_whole():
    assert "10.0.0.1-" in scope.hosts_in_command("nmap 10.0.0.1-")
    assert "10.0.0.-" in scope.hosts_in_command("nmap 10.0.0.-")
    assert "10.0.0.-200" in scope.hosts_in_command("nmap -sn 10.0.0.-200 -oG -")
    allowed = ["10.0.0.0/25"]
    assert [h for h in scope.hosts_in_command("nmap 10.0.0.1-") if not scope.in_scope(h, allowed)] == ["10.0.0.1-"]


def test_an_integer_after_an_option_without_a_value_is_still_a_host():
    assert scope.hosts_in_command("nmap --open 3405803797") == ["203.0.113.21"]
    assert scope.hosts_in_command("wget --timestamping 3405803797") == ["203.0.113.21"]
    assert scope.hosts_in_command("curl --retry-all-errors 3405803797") == ["203.0.113.21"]
    assert scope.hosts_in_command("curl --ignore-content-length 3405803797") == ["203.0.113.21"]
    assert scope.hosts_in_command("wget --no-timeout 3405803797") == ["203.0.113.21"]
