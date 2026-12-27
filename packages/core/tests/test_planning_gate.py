"""The planning gate lets through only light footprinting of hosts the operator named."""

import pytest
from redcell_core.engine.planning import gate
from redcell_core.engine.planning.gate import Budget, Named, Probe, check


def _named(text="Test https://app.acme.com/login and 10.10.11.5, scope 10.10.20.0/24") -> Named:
    n = Named()
    n.add_text(text)
    return n


def _ok(result) -> Probe:
    assert isinstance(result, Probe), result
    return result


def _blocked(result) -> str:
    assert isinstance(result, dict) and result.get("blocked") is True, result
    return result["error"]


def test_named_hosts_come_from_urls_domains_ips_and_ranges():
    n = _named()
    assert {"app.acme.com", "10.10.11.5"} <= n.hosts
    assert "https://app.acme.com/login" in n.urls
    assert n.networks == {"10.10.20.0/24"}
    restored = Named.from_json(n.to_json())
    assert restored.hosts == n.hosts and restored.urls == n.urls


@pytest.mark.parametrize("tool,args", [
    ("dns_lookup", {"host": "app.acme.com"}),
    ("dns_lookup", {"host": "10.10.11.5"}),
    ("whois_lookup", {"target": "acme.com"}),
    ("whois_lookup", {"target": "10.10.20.7"}),
    ("ct_lookup", {"domain": "acme.com"}),
    ("http_probe", {"url": "https://app.acme.com/login"}),
    ("http_probe", {"url": "https://app.acme.com/robots.txt", "method": "HEAD"}),
    ("http_probe", {"url": "http://10.10.11.5:8080/"}),
    ("http_probe", {"url": "app.acme.com/sitemap.xml"}),
    ("port_check", {"host": "10.10.11.5"}),
])
def test_each_allowed_footprint_passes(tool, args):
    probe = _ok(check(tool, args, _named(), Budget()))
    assert probe.tool == tool


@pytest.mark.parametrize("tool", ["shell_exec", "run_command", "nmap_scan", "nuclei_scan", "web_discover",
                                  "msf_run", "msf_payload", "delegate", "record_finding", "browser_open",
                                  "start_listener", "start_run", "finish", ""])
def test_everything_beyond_footprinting_is_refused(tool):
    assert "not available while planning" in _blocked(check(tool, {"target": "app.acme.com"}, _named(), Budget()))


@pytest.mark.parametrize("tool,args,needle", [
    ("port_check", {"host": "10.10.11.5", "ports": "1-65535"}, "ports"),
    ("http_probe", {"url": "https://app.acme.com/login", "headers": {"Authorization": "x"}}, "headers"),
    ("http_probe", {"url": "https://app.acme.com/login", "data": "user=admin&pass=admin"}, "data"),
    ("http_probe", {"url": "https://app.acme.com/", "wordlist": "common.txt"}, "wordlist"),
    ("http_probe", {"url": "https://app.acme.com/login", "method": "POST"}, "POST"),
    ("http_probe", {"url": "https://app.acme.com/login", "method": "PUT"}, "PUT"),
    ("http_probe", {"url": "https://admin:admin@app.acme.com/"}, "credentials"),
    ("http_probe", {"url": "https://app.acme.com/admin"}, "/admin"),
    ("http_probe", {"url": "https://app.acme.com/?id=1'"}, "only fetches"),
    ("http_probe", {"url": "https://app.acme.com:2222/"}, "2222"),
    ("http_probe", {"url": "ftp://app.acme.com/"}, "not a valid"),
    ("port_check", {"host": "10.10.20.0/24"}, "one host at a time"),
    ("dns_lookup", {"host": "*.acme.com"}, "one host at a time"),
    ("dns_lookup", {"host": "acme.com; rm -rf /"}, "one host at a time"),
    ("dns_lookup", {"host": "$(id)"}, "not a valid"),
    ("ct_lookup", {"domain": "10.10.11.5"}, "domain name"),
])
def test_sweeps_fuzzing_writes_and_logins_are_refused(tool, args, needle):
    assert needle in _blocked(check(tool, args, _named(), Budget()))


@pytest.mark.parametrize("tool,args", [
    ("http_probe", {"url": "https://evil.example.net/"}),
    ("http_probe", {"url": "https://other.acme.com/"}),
    ("port_check", {"host": "10.10.20.7"}),
    ("port_check", {"host": "acme.com"}),
    ("dns_lookup", {"host": "evil.example.net"}),
    ("whois_lookup", {"target": "192.168.1.1"}),
    ("ct_lookup", {"domain": "example.org"}),
])
def test_hosts_the_operator_did_not_name_are_refused(tool, args):
    assert "not named by the operator" in _blocked(check(tool, args, _named(), Budget()))


def test_hosts_ruled_out_by_the_operator_are_never_named():
    n = _named("Test *.example.com. payments.example.com is out of scope, never touch it. Also skip 10.0.0.5")
    assert n.hosts == {"example.com"}
    assert {"payments.example.com", "10.0.0.5"} <= n.excluded_hosts
    for tool, args in [
        ("port_check", {"host": "payments.example.com"}),
        ("http_probe", {"url": "http://10.0.0.5:8080/"}),
        ("dns_lookup", {"host": "payments.example.com"}),
        ("whois_lookup", {"target": "10.0.0.5"}),
    ]:
        assert "not named by the operator" in _blocked(check(tool, args, n, Budget()))
    assert isinstance(check("port_check", {"host": "example.com"}, n, Budget()), Probe)


def test_exclusions_cover_labelled_lists_wildcards_and_networks():
    n = _named("Test app.example.com and 10.10.20.0/24")
    n.add_text("Exclusions: payments.example.com, 10.10.20.7")
    assert {"payments.example.com", "10.10.20.7"} <= n.excluded_hosts
    assert "payments.example.com" not in n.hosts
    assert "not named by the operator" in _blocked(check("port_check", {"host": "payments.example.com"}, n, Budget()))
    assert "not named by the operator" in _blocked(check("whois_lookup", {"target": "10.10.20.7"}, n, Budget()))
    assert isinstance(check("whois_lookup", {"target": "10.10.20.8"}, n, Budget()), Probe)

    wildcard = _named("Test app.example.com")
    wildcard.add_text("Never touch *.example.com")
    assert "app.example.com" not in wildcard.hosts
    assert not wildcard.names_host("app.example.com") and not wildcard.names_host("api.example.com")

    revoked = _named("Test app.example.com. app.example.com is out of scope.")
    assert "app.example.com" not in revoked.hosts
    assert "not named by the operator" in _blocked(check("port_check", {"host": "app.example.com"}, revoked, Budget()))


def test_comma_separated_exclusion_items_stay_excluded():
    n = Named()
    n.add_text("Never touch a.example.com, b.example.com")
    assert {"a.example.com", "b.example.com"} <= n.excluded_hosts
    assert not n.hosts
    for host in ("a.example.com", "b.example.com"):
        assert "not named by the operator" in _blocked(check("port_check", {"host": host}, n, Budget()))

    contrast = Named()
    contrast.add_text("Never touch a.example.com, but test b.example.com")
    assert "a.example.com" not in contrast.hosts
    assert "b.example.com" in contrast.hosts and contrast.names_host("b.example.com")
    assert "not named by the operator" in _blocked(check("port_check", {"host": "a.example.com"},
                                                        contrast, Budget()))
    assert isinstance(check("port_check", {"host": "b.example.com"}, contrast, Budget()), Probe)


def test_a_positive_instruction_after_a_negative_one_is_not_excluded():
    n = Named()
    n.add_text("Never touch payments.example.com and test app.example.com")
    assert "payments.example.com" in n.excluded_hosts and "payments.example.com" not in n.hosts
    assert "app.example.com" in n.hosts and n.names_host("app.example.com")
    assert "not named by the operator" in _blocked(check("port_check", {"host": "payments.example.com"},
                                                        n, Budget()))
    assert isinstance(check("port_check", {"host": "app.example.com"}, n, Budget()), Probe)


def test_cues_inside_targets_do_not_make_them_exclusions():
    n = Named()
    n.add_text("Test skip.example.com and https://app.acme.com/exclusions")
    assert "skip.example.com" in n.hosts and n.names_host("skip.example.com")
    assert "app.acme.com" in n.hosts and "https://app.acme.com/exclusions" in n.urls
    assert not n.excluded_hosts
    assert isinstance(check("port_check", {"host": "skip.example.com"}, n, Budget()), Probe)
    assert isinstance(check("http_probe", {"url": "https://app.acme.com/exclusions"}, n, Budget()), Probe)


def test_urls_keep_commas_and_semicolons_when_clauses_are_split():
    n = Named()
    n.add_text("Test https://app.acme.com/search?q=a,b and https://app.acme.com/a;b")
    assert "https://app.acme.com/search?q=a,b" in n.urls
    assert "https://app.acme.com/a;b" in n.urls
    assert isinstance(check("http_probe", {"url": "https://app.acme.com/search?q=a,b"}, n, Budget()), Probe)
    assert isinstance(check("http_probe", {"url": "https://app.acme.com/a;b"}, n, Budget()), Probe)


def test_bare_ipv6_addresses_and_ranges_are_extracted_for_exclusions():
    n = Named()
    n.add_text("Test app.example.com. Exclude 2001:db8::5 and 2001:db8:abcd::/48")
    assert "2001:db8::5" in n.excluded_hosts
    assert "2001:db8:abcd::/48" in n.excluded_networks
    n.add_values(["2001:db8::5", "2001:db8:abcd::7"])
    assert "2001:db8::5" not in n.hosts
    assert "not named by the operator" in _blocked(check("port_check", {"host": "2001:db8::5"}, n, Budget()))
    assert "not named by the operator" in _blocked(check("port_check", {"host": "2001:0db8::5"}, n, Budget()))
    assert "not named by the operator" in _blocked(check("dns_lookup", {"host": "2001:db8:abcd::7"},
                                                        n, Budget()))


def test_the_call_cap_and_the_cost_cap_stop_lookups():
    args = {"host": "app.acme.com"}
    assert "budget" in _blocked(check("dns_lookup", args, _named(), Budget(calls_used=3, calls_cap=3)))
    assert "cost cap" in _blocked(check("dns_lookup", args, _named(), Budget(cost_used=0.6, cost_cap=0.5)))
    assert Budget(calls_used=1, calls_cap=3).left() == 2


def test_commands_are_fixed_and_quoted():
    probe = _ok(check("http_probe", {"url": "https://app.acme.com/login"}, _named(), Budget()))
    assert probe.command.startswith("curl ") and " https://app.acme.com/login " in probe.command
    assert "-X" not in probe.command and "-d " not in probe.command
    ports = _ok(check("port_check", {"host": "10.10.11.5"}, _named(), Budget())).command
    assert "for p in 80 443 8000 8080 8443 8888" in ports


def test_parsers_return_compact_facts():
    http = gate.parse_http("HTTP/1.1 301 Moved\r\nLocation: /x\r\n\r\nHTTP/2 200\r\nServer: nginx\r\n"
                           "X-Powered-By: PHP/8.1\r\n\r\n\n== body\n<html><title> Acme  Portal </title>"
                           "<link href=/wp-content/x.css></html>")
    assert http["status"] == "HTTP/2 200" and http["title"] == "Acme Portal"
    assert "nginx" in http["tech"] and "WordPress" in http["tech"]
    assert gate.parse_port_check("80 open\n443 closed\n8080 open\n")["open"] == [80, 8080]
    dns = gate.parse_dns("== A\n1.2.3.4\n== MX\n10 mx.acme.com.\n")
    assert dns["records"] == {"A": ["1.2.3.4"], "MX": ["10 mx.acme.com."]}
    ct = gate.parse_ct('[{"name_value":"a.acme.com\\nwww.acme.com"},{"name_value":"*.acme.com"},'
                       '{"name_value":"evil.net"}]', "acme.com")
    assert ct["names"] == ["a.acme.com", "acme.com", "www.acme.com"]
