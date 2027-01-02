"""The planning gate lets through only light footprinting of hosts the operator named."""

import time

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


@pytest.mark.parametrize("text,hosts", [
    ("Out of scope: https://a.example.com,https://b.example.com", {"a.example.com", "b.example.com"}),
    ("Out of scope: https://a.example.com;b.example.com", {"a.example.com", "b.example.com"}),
    ("Out of scope: https://a.example.com/x,https://b.example.com/y", {"a.example.com", "b.example.com"}),
    ("Out of scope: https://*.example.com", {"example.com"}),
    ("Out of scope: https://a.example.com:99999", {"a.example.com"}),
])
def test_hosts_in_joined_or_malformed_urls_are_excluded(text, hosts):
    n = _named(text)
    assert n.excluded_hosts == hosts
    n.add_values(sorted(hosts))
    assert not n.hosts and not n.urls


def test_an_ipv4_mapped_address_is_excluded_in_both_forms():
    n = _named("Exclude ::ffff:192.0.2.5")
    n.add_values(["::ffff:192.0.2.5", "192.0.2.5", "192.0.2.6"])
    assert n.hosts == {"192.0.2.6"}
    for host in ("::ffff:192.0.2.5", "::ffff:c000:205", "192.0.2.5"):
        assert "not named by the operator" in _blocked(check("port_check", {"host": host}, n, Budget()))
    assert _named("Skip 10.0.0.5:: and 10.0.0.6:8080").excluded_hosts == {"10.0.0.5", "10.0.0.6"}


@pytest.mark.parametrize("text", [
    "Out of scope: load test host app.example.com",
    "Out of scope: db.example.com, load test host app.example.com",
    "Out of scope: the load and test host app.example.com",
    "Out of scope: db.example.com, but the load test host app.example.com too",
])
def test_descriptions_in_a_labelled_exclusion_do_not_end_it(text):
    n = Named()
    n.exclude_text(text)
    assert "app.example.com" in n.excluded_hosts


@pytest.mark.parametrize("text", [
    "Out of scope: db.example.com, but test app.example.com",
    "Out of scope: db.example.com but please scan app.example.com",
    "Out of scope: db.example.com, however app.example.com is in scope",
    "Out of scope: db.example.com except app.example.com which is allowed",
])
def test_an_explicit_contrast_ends_a_labelled_exclusion(text):
    n = _named(text)
    assert n.excluded_hosts == {"db.example.com"}
    assert n.hosts == {"app.example.com"}


@pytest.mark.parametrize("text,hosts", [
    ("skip db01", {"db01"}),
    ("do not touch localhost", {"localhost"}),
    ("do not touch github.com", {"github.com"}),
    ("do not touch github.com/org/repo, db01", {"github.com", "db01"}),
    ("github.com is out of scope", {"github.com"}),
    ("Skip files.zip", {"files.zip"}),
    ("Skip db01, test-db and the payroll server.", {"db01", "test-db", "payroll"}),
    ("Out of scope: localhost, intranet", {"localhost", "intranet"}),
    ("Stay away from db01:5432 for now", {"db01"}),
    ("Test everything except db01", {"db01"}),
])
def test_bare_and_filtered_names_are_excluded_in_negative_clauses(text, hosts):
    n = _named(text)
    assert n.excluded_hosts == hosts
    n.add_values([*sorted(hosts), "app.example.com"])
    assert n.hosts == {"app.example.com"}


@pytest.mark.parametrize("text", [
    "Do not touch it, test app.example.com",
    "Never touch production. Test app.example.com",
    "Avoid brute force attempts, but test app.example.com",
    "Do not scan anything or everything, but test app.example.com",
    "Test app.example.com on db01 and github.com",
])
def test_ordinary_words_are_not_excluded_hosts(text):
    n = _named(text)
    assert not n.excluded_hosts
    assert n.hosts == {"app.example.com"}


def test_a_bare_excluded_label_only_matches_itself():
    n = _named("Skip example")
    n.add_values(["example", "app.example", "example.com"])
    assert n.hosts == {"app.example", "example.com"}


@pytest.mark.parametrize("text", [
    "Out of scope:\n- a.example.com\n- b.example.com",
    "Out of scope:\r\n* a.example.com\r\n* b.example.com",
    "Out of scope:\n1. a.example.com\n2. b.example.com",
    "Out of scope:\na.example.com\nb.example.com",
    "Out of scope:\n\n- a.example.com\n- load test host b.example.com",
    "Out of scope:\n- https://a.example.com/x\n- test server b.example.com",
    "Out of scope\n- a.example.com\n- b.example.com",
    "## Out of scope\n- a.example.com\n- b.example.com",
    "**Out of scope:**\n- a.example.com (billing)\n- b.example.com",
    "The following hosts are out of scope:\n- a.example.com\n- b.example.com",
    "Do not touch these hosts:\n- a.example.com\n- b.example.com",
    "Out of scope: a.example.com,\nb.example.com",
    "Out of scope:\n- a.example.com\n\n- b.example.com",
    "Never touch a.example.com,\nb.example.com",
    "Never touch a.example.com and\nb.example.com",
    "Never touch a.example.com,\n- b.example.com",
    "The hosts a.example.com, b.example.com are out of scope",
    "a.example.com, b.example.com are out of scope",
    "Our servers a.example.com, https://b.example.com/x and the host a.example.com are off limits",
    "Out of scope:\nDatabases:\n- a.example.com\n- b.example.com",
])
def test_every_line_of_an_exclusion_list_is_excluded(text):
    n = _named(text)
    assert n.excluded_hosts == {"a.example.com", "b.example.com"}
    assert not n.hosts and not n.urls


@pytest.mark.parametrize("after", [
    "\nIn scope:\n- app.example.com",
    "\nTargets:\napp.example.com",
    "\n**In scope:** app.example.com",
    "\n## Targets\n- app.example.com",
    "\n\napp.example.com",
    "\nTest app.example.com",
    "\n- app.example.com is in scope",
    "\nWe want to look at app.example.com",
    "\nThe shop runs on app.example.com",
])
def test_an_exclusion_list_ends_at_a_label_a_blank_line_or_an_instruction(after):
    n = _named("Out of scope:\n- a.example.com\n- db01" + after)
    assert n.excluded_hosts == {"a.example.com", "db01"}
    assert n.hosts == {"app.example.com"}


def test_lines_after_an_inline_exclusion_are_judged_on_their_own():
    n = _named("- Out of scope: a.example.com\n- Limit app.example.com to 5 requests a second")
    assert n.excluded_hosts == {"a.example.com"} and n.hosts == {"app.example.com"}
    n = _named("In scope:\n- app.example.com\nOut of scope:\n- test-db\n- the payroll server\n- intranet")
    assert n.excluded_hosts == {"test-db", "payroll", "intranet"} and n.hosts == {"app.example.com"}


@pytest.mark.parametrize("text,hosts", [
    ("db01 is out of scope", {"db01"}),
    ("db01 and db02 are off limits", {"db01", "db02"}),
    ("db01, a.example.com and the payroll server are out of scope", {"db01", "a.example.com", "payroll"}),
    ("Test app.example.com, but localhost is off limits", {"localhost"}),
    ("db01 isn't in scope", {"db01"}),
    ("It is out of scope", set()),
    ("Everything else is off limits", set()),
    ("skip db01 for now, db02", {"db01", "db02"}),
    ("skip db01 for now and db02", {"db01", "db02"}),
    ("skip db01 (the old one), db02", {"db01", "db02"}),
    ("skip db01 until next monday, test app.example.com", {"db01"}),
    ("Out of scope: load test host db01", {"db01"}),
    ("Out of scope: load test host payroll, load test hosts db01 and db02 for now", {"payroll", "db01", "db02"}),
    ("Out of scope: none", set()),
])
def test_bare_names_are_excluded_around_fillers_and_before_the_cue(text, hosts):
    assert _named(text).excluded_hosts == hosts


def test_an_ipv4_mapped_network_also_covers_plain_ipv4():
    n = _named("Exclude ::ffff:192.0.2.0/120")
    n.add_values(["192.0.2.5", "::ffff:192.0.2.5", "192.0.2.0/25", "192.0.3.5"])
    assert n.hosts == {"192.0.3.5"} and not n.networks
    n = _named("Exclude 192.0.2.0/24")
    n.add_values(["::ffff:192.0.2.5"])
    assert not n.hosts


@pytest.mark.parametrize("text", [
    "Out of scope: a.example.com and test b.example.com",
    "Out of scope: a.example.com, test b.example.com",
    "Out of scope: a.example.com; please scan https://b.example.com/",
    "Never touch a.example.com,\nbut test b.example.com",
    "Never touch a.example.com\nb.example.com",
    "Test b.example.com, a.example.com is out of scope",
    "In scope: b.example.com, a.example.com is out of scope",
])
def test_targets_beside_an_exclusion_stay_named(text):
    n = _named(text)
    assert n.excluded_hosts == {"a.example.com"}
    assert n.hosts == {"b.example.com"}


def test_an_instruction_inside_a_labelled_list_only_covers_its_own_item():
    n = _named("Out of scope: a.example.com, test b.example.com, c.example.com")
    assert n.excluded_hosts == {"a.example.com", "c.example.com"} and n.hosts == {"b.example.com"}


def test_values_in_a_valid_url_are_not_excluded_hosts():
    n = _named("Out of scope: https://a.example.com/search?tags=x,b.example.com")
    assert n.excluded_hosts == {"a.example.com"}


@pytest.mark.parametrize("network", ["::ffff:0:0/95", "::/0", "::ffff:0:0/96"])
def test_an_ipv6_supernet_of_the_mapped_range_covers_plain_ipv4(network):
    n = _named(f"Exclude {network}")
    n.add_values(["192.0.2.5", "10.0.0.0/24"])
    assert not n.hosts and not n.networks
    other = _named("Exclude 2001:db8::/32")
    other.add_values(["192.0.2.5"])
    assert other.hosts == {"192.0.2.5"}


ADVERSARIAL = {
    "host and": "host and " * 200,
    "host and, long": "host and " * 3000,
    "host": "host " * 4000,
    "host and with cue": "host and " * 2000 + "x are out of scope",
    "commas": "a, " * 2000,
    "skip x": "skip " + "x " * 3000,
    "skip list": "skip " + "db1, " * 4000,
    "bullets": "out of scope: " + "- a.b\n" * 2000,
    "domain bullets": "out of scope:\n" + "- a.bc\n" * 2800,
    "spaces": "skip" + " " * 19000 + "x",
    "newlines": "skip:" + "\n" * 19000 + "x",
    "mixed blanks": "skip:" + " \n\t" * 6000 + "x",
    "colons": "skip " + ":" * 19000 + "g",
    "comma run": "skip " + "," * 19000 + "g",
    "slashes": "skip " + "/" * 19000 + "g",
    "underscores": "skip " + "_" * 19000 + ".",
    "hyphens": "skip a" + "-" * 19000 + " x",
    "dots": "skip a" + "." * 19000 + "b c",
    "labels": "a." * 9900 + "1",
    "hyphen labels": "a-" * 9900 + ".",
    "quotes": "skip " + "'\"" * 9000 + "x",
    "parentheses": "skip a (b " * 1900,
    "cues": "x is out of scope, " * 1000,
    "never touch": "never touch a, " * 1300,
    "skip": "skip " * 3900,
    "label words": "exclude " + "the hosts " * 1900,
    "please": "please " * 2800,
    "ips": "Test " + "10.0.0.1 " * 1000 + "\nSkip " + "10.0.0.2 " * 1000,
    "networks": "Skip " + " ".join(f"10.{i % 256}.{i // 256}.0/24" for i in range(700)) + "\nTest "
                + " ".join(f"11.{i % 256}.{i // 256}.1" for i in range(700)),
    "domains": "Skip " + " ".join(f"a{i}.bc" for i in range(1200)) + "\nTest "
               + " ".join(f"b{i}.cd" for i in range(1000)),
    "urls": "skip https://" + "a.bc,https://" * 1500,
    "ipv6": "skip " + ":." * 9500 + "g",
    "401 hosts": ", ".join(f"h{i}.example.com" for i in range(401)) + " are out of scope",
    "long roe": "note\n" * 11990 + "Never touch payments.example.com and the old billing host",
    "long host list": ", ".join(f"h{i}.example.com" for i in range(3300)) + " are out of scope",
    "repeated cues": "don't target, " * 1400,
    "spaced hosts": "skip " + "db01 " * 4000,
    "listed hosts": "never touch " + "a1, " * 4000,
    "distinct spaced hosts": "skip " + " ".join(f"db{i}" for i in range(4000)),
    "filler words": "skip " + "db01 slow old " * 2000,
    "oversized": "skip db01, " * 100000,
}


@pytest.mark.parametrize("text", ADVERSARIAL.values(), ids=ADVERSARIAL.keys())
def test_exclusion_parsing_time_is_bounded(text):
    for parse in (Named().add_text, Named().exclude_text):
        started = time.process_time()
        parse(text)
        assert time.process_time() - started < 1


@pytest.mark.parametrize("prefix", ["", "The hosts "])
@pytest.mark.parametrize("count", [401, 3000])
def test_every_host_of_a_long_subject_list_is_excluded(prefix, count):
    hosts = {f"h{i}.example.com" for i in range(count)}
    n = _named(prefix + ", ".join(sorted(hosts)) + " are out of scope")
    assert n.excluded_hosts == hosts and not n.hosts
    n.add_values(["h0.example.com"])
    assert not n.names_host("h0.example.com")


@pytest.mark.parametrize("roe", [
    "note\n" * 4000 + "Never touch payments.example.com",
    "note " * 12000 + "\nOut of scope:\n- payments.example.com",
    "Out of scope:\n" + "- db01\n" * 9000 + "- payments.example.com",
    "Out of scope: " + "db01, " * 9000 + "payments.example.com",
])
def test_exclusions_deep_in_a_long_text_are_kept(roe):
    n = Named()
    n.exclude_text(roe)
    n.add_values(["payments.example.com", "app.example.com"])
    assert n.hosts == {"app.example.com"}


@pytest.mark.parametrize("method", ["exclude_text", "add_text"])
def test_a_text_too_long_to_read_blocks_every_lookup(method):
    n = _named("Test early.example.com")
    getattr(n, method)("x " * gate.TEXT_CAP + "Never touch payments.example.com")
    n.add_values(["app.example.com", "https://app.example.com/", "10.0.0.0/24"])
    n.add_text("Test late.example.com")
    for named in (n, Named.from_json(n.to_json())):
        assert not named.hosts and not named.urls and not named.networks
        for host in ("app.example.com", "early.example.com", "late.example.com", "payments.example.com"):
            assert "could not be read in full" in _blocked(check("port_check", {"host": host}, named, Budget()))
        assert "could not be read in full" in _blocked(
            check("http_probe", {"url": "https://app.example.com/"}, named, Budget()))


@pytest.mark.parametrize("text,hosts", [
    ("skip a1 and b1, c1", {"a1", "b1", "c1"}),
    ("skip db01 because the login page there is very slow, db02", {"db01", "db02"}),
    ("skip db01 please, db02", {"db01", "db02"}),
    ("skip db01 and and and and and db02", {"db01", "db02"}),
    ("Exclude the following of the following of the following of the hosts: load test host db01", {"db01"}),
])
def test_long_fillers_and_repeats_do_not_drop_items(text, hosts):
    assert _named(text).excluded_hosts == hosts


@pytest.mark.parametrize("cue,separator", [("skip ", " "), ("never touch ", ", "), ("skip ", " and "),
                                           ("Out of scope: ", " ")])
def test_every_name_of_a_long_bare_list_is_excluded(cue, separator):
    hosts = {f"db{i}" for i in range(4000)}
    assert _named(cue + separator.join(sorted(hosts))).excluded_hosts == hosts


@pytest.mark.parametrize("text,hosts", [
    ("skip db01 db02 db03", {"db01", "db02", "db03"}),
    ("skip db01 db02 and db03", {"db01", "db02", "db03"}),
    ("never touch web1 web2, db01", {"web1", "web2", "db01"}),
    ("skip db01 old test-db slow db03, db04", {"db01", "test-db", "db03", "db04"}),
    ("skip db01 a.example.com db02", {"db01", "a.example.com", "db02"}),
    ("skip db01 (a copy of db02), db03", {"db01", "db02", "db03"}),
    ("skip db01 because it is fine, db02", {"db01", "db02"}),
    ("Out of scope: a.example.com db01, load test host test-db in rack", {"a.example.com", "db01", "test-db", "rack"}),
    ("db01, db02 db03 are off limits", {"db01", "db02", "db03"}),
    ("skip db01 for 2 weeks, payroll", {"db01", "payroll"}),
])
def test_host_like_names_are_never_taken_as_filler(text, hosts):
    assert _named(text).excluded_hosts == hosts


def test_control_characters_in_the_text_are_harmless():
    assert _named("Test app.example.com \x007\x00 \x01 \x02").hosts == {"app.example.com"}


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


@pytest.mark.parametrize("reply,summary", [
    ("% This is the RIPE Database query service.\n\ninetnum:        192.0.2.0 - 192.0.2.255\n"
     "netname:        EXAMPLE-NET\ncountry:        NL\norg:            ORG-EX1-RIPE\nstatus:         ASSIGNED PA\n\n"
     "organisation:   ORG-EX1-RIPE\norg-name:       Example B.V.\n",
     ["inetnum:        192.0.2.0 - 192.0.2.255", "netname:        EXAMPLE-NET", "country:        NL",
      "org:            ORG-EX1-RIPE", "org-name:       Example B.V."]),
    ("inet6num:       2001:db8::/32\norg-name:       Example B.V.\n",
     ["inet6num:       2001:db8::/32", "org-name:       Example B.V."]),
    ("NetRange:       198.51.100.0 - 198.51.100.255\nCIDR:           198.51.100.0/24\nNetName:        EXAMPLE\n"
     "Parent:         NET198\nOrgName:        Example Inc.\nOrgId:          EX-1\nCountry:        US\n",
     ["NetRange:       198.51.100.0 - 198.51.100.255", "CIDR:           198.51.100.0/24", "NetName:        EXAMPLE",
      "OrgName:        Example Inc.", "Country:        US"]),
])
def test_whois_summary_names_the_range_and_its_owner(reply, summary):
    assert gate.parse_whois(reply) == {"summary": summary}


def test_parse_http_reports_curl_errors_in_error_field():
    failed = gate.parse_http("curl: (6) Could not resolve host: shop.example.com\n\n== body\n")
    assert failed["status"] == ""
    assert failed["headers"] == {}
    assert failed["tech"] == []
    assert failed["error"] == "curl: (6) Could not resolve host: shop.example.com"

    timed_out = gate.parse_http("curl: (28) Connection timed out\n")
    assert timed_out["status"] == ""
    assert timed_out["error"] == "curl: (28) Connection timed out"

    empty = gate.parse_http("")
    assert empty["status"] == ""
    assert empty["error"] == ""


@pytest.mark.parametrize("text,excluded,hosts", [
    ("Out of scope:\n- a.example.com\nDatabases:\n- b.example.com", {"a.example.com", "b.example.com"}, set()),
    ("leave db01 alone", {"db01"}, set()),
    ("Out of scope: https://a.example.com/x,b.example.com", {"a.example.com", "b.example.com"}, set()),
])
def test_exclusion_phrasings_from_issue_735_are_read(text, excluded, hosts):
    n = _named(text)
    assert n.excluded_hosts == excluded
    n.add_values([*sorted(excluded), "app.example.com"])
    assert n.hosts == {"app.example.com"} | hosts


def test_a_targets_heading_still_ends_an_exclusion_list():
    n = _named("Out of scope:\n- a.example.com\nTargets:\n- b.example.com")
    assert n.excluded_hosts == {"a.example.com"} and n.hosts == {"b.example.com"}


@pytest.mark.parametrize("text", ["leave me alone and scan app.example.com",
                                  "leave me alone and you can scan app.example.com",
                                  "leave us alone, you can scan app.example.com"])
def test_leave_me_alone_in_planning_text_keeps_the_target(text):
    n = _named(text)
    assert n.excluded_hosts == set() and n.hosts == {"app.example.com"}


def test_a_host_that_starts_like_a_pronoun_is_still_left_alone():
    n = _named("leave us-east-1 alone")
    assert n.excluded_hosts == {"us-east-1"}


@pytest.mark.parametrize("host", ["b.company.md", "api.backup.zip", "company.md", "tools.sh", "192.0.2.9"])
def test_a_host_after_a_comma_in_a_path_is_excluded_whatever_its_ending(host):
    n = _named(f"Out of scope: https://a.example.com/x,{host}")
    assert n.excluded_hosts == {"a.example.com", host}


def test_a_file_name_after_a_comma_in_a_path_is_not_read_as_a_host():
    n = _named("Out of scope: https://a.example.com/files/a,backup.zip")
    assert n.excluded_hosts == {"a.example.com"}
    n.add_values(["api.backup.zip"])
    assert n.hosts == {"api.backup.zip"}


def test_structured_exclusions_normalize_hosts_ignore_ports_and_beat_scope_and_targets():
    n = Named()
    n.exclude_values([
        "http://admin.example.com:8443/panel",
        "b.example.com:443",
        "*.prod.example.com:8443",
        "[2001:db8::1]:8443",
        "10.0.0.0/24",
        "payroll",
    ])
    n.add_values([
        "https://admin.example.com:9000",
        "https://b.example.com:80",
        "api.prod.example.com",
        "2001:db8::1",
        "10.0.0.5",
        "payroll",
        "https://app.example.com",
    ])
    n.add_text("- Test b.example.com and app.example.com")
    assert n.hosts == {"app.example.com"}
    assert "admin.example.com" in n.excluded_hosts
    assert "b.example.com" in n.excluded_hosts
    assert "prod.example.com" in n.excluded_hosts
    assert "2001:db8::1" in n.excluded_hosts
    assert "payroll" in n.excluded_hosts
    assert "10.0.0.0/24" in n.excluded_networks
    assert "off limits" in _blocked(check("http_probe", {"url": "https://admin.example.com:443/"}, n, Budget()))
    assert "off limits" in _blocked(check("dns_lookup", {"host": "b.example.com"}, n, Budget()))
    assert "off limits" in _blocked(check("port_check", {"host": "10.0.0.5"}, n, Budget()))
    assert _ok(check("dns_lookup", {"host": "app.example.com"}, n, Budget())).target == "app.example.com"


def test_structured_exclusions_prune_already_named_hosts():
    n = Named()
    n.add_values(["https://admin.example.com:443", "https://app.example.com"])
    assert "admin.example.com" in n.hosts
    n.exclude_values(["admin.example.com:8443"])
    assert n.hosts == {"app.example.com"}
    assert all("admin.example.com" not in u for u in n.urls)


def test_structured_exclusions_support_short_ipv4_ranges_single_label_wildcards_and_integer_ips():
    ranged = Named()
    ranged.exclude_values(["10.0.0.1-9"])
    ranged.add_values(["10.0.0.1", "10.0.0.5", "10.0.0.9", "10.0.0.10"])
    assert ranged.hosts == {"10.0.0.10"}
    assert "off limits" in _blocked(check("port_check", {"host": "10.0.0.5"}, ranged, Budget()))

    wild = Named()
    wild.exclude_values(["*.internal"])
    wild.add_values(["internal", "api.internal", "sub.api.internal", "api.external"])
    assert wild.hosts == {"api.external"}
    assert "off limits" in _blocked(check("dns_lookup", {"host": "api.internal"}, wild, Budget()))

    plain_label = Named()
    plain_label.exclude_values(["dev"])
    plain_label.add_values(["dev", "app.dev"])
    assert plain_label.hosts == set()

    int_to_dotted = Named()
    int_to_dotted.exclude_values(["2130706433"])
    int_to_dotted.add_values(["127.0.0.1", "10.0.0.5"])
    assert int_to_dotted.hosts == {"10.0.0.5"}
    assert "off limits" in _blocked(check("port_check", {"host": "127.0.0.1"}, int_to_dotted, Budget()))

    dotted_to_int = Named()
    dotted_to_int.exclude_values(["127.0.0.1"])
    dotted_to_int.add_values(["2130706433", "10.0.0.5"])
    assert dotted_to_int.hosts == {"10.0.0.5"}
    assert "off limits" in _blocked(check("port_check", {"host": "2130706433"}, dotted_to_int, Budget()))
    assert "off limits" in _blocked(check("http_probe", {"url": "http://2130706433/"}, dotted_to_int, Budget()))


def test_add_values_normalizes_bracketed_ipv6_with_port():
    n = Named()
    n.add_values(["[2001:db8::1]:8443", "[10.0.0.5]:8443"])
    assert n.hosts == {"2001:db8::1"}
    assert _ok(check("port_check", {"host": "2001:db8::1"}, n, Budget())).target == "2001:db8::1"


@pytest.mark.parametrize(("value", "host"), [
    ("Example.COM.", "example.com"),
    ("[::1]", "::1"),
    ("a b", None),
    ("-x.com", None),
    ("", None),
])
def test_normalize_host(value, host):
    assert gate.normalize_host(value) == host


@pytest.mark.parametrize(("value", "url"), [
    ("HTTPS://Example.com", "https://example.com/"),
    ("http://[::1]:8080/a?b=1#c", "http://[::1]:8080/a?b=1"),
    ("http://x.com:99999/", None),
    ("ftp://x.com", None),
    ("x.com", None),
])
def test_normalize_url(value, url):
    assert gate.normalize_url(value) == url
