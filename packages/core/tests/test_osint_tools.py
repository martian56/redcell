"""Structured OSINT wrappers: subfinder subdomain enumeration (issue #307)."""

from redcell_core.engine import osint_tools as ot


def test_command_quotes_the_domain():
    assert ot.build_subfinder_command("example.com") == "subfinder -silent -d example.com"
    assert "evil; rm -rf /" not in ot.build_subfinder_command("evil; rm -rf /").replace(
        "'evil; rm -rf /'", ""
    )


def test_parse_keeps_valid_deduped_subdomains():
    out = "api.example.com\nwww.example.com\napi.example.com\nExample.com\n"
    assert ot.parse_subdomains(out, root="example.com") == [
        "api.example.com", "www.example.com", "example.com",
    ]


def test_parse_filters_out_of_scope_and_junk():
    out = "api.example.com\nnotadomain\nevil.attacker.net\n\n* .example.com\n"
    assert ot.parse_subdomains(out, root="example.com") == ["api.example.com"]


def test_parse_keeps_names_under_an_encoded_top_level_domain():
    assert ot.parse_subdomains("www.xn--e1afmkfd.xn--p1ai\n", root="xn--e1afmkfd.xn--p1ai") == [
        "www.xn--e1afmkfd.xn--p1ai",
    ]


def test_parse_drops_addresses_and_names_that_end_in_a_number():
    assert ot.parse_subdomains("10.0.0.5\na.example.123\na.example.xn--\na.example.xn--p1ai-\n") == []


def test_parse_without_root_keeps_all_valid_hostnames():
    out = "a.example.com\nb.other.org\n"
    assert ot.parse_subdomains(out) == ["a.example.com", "b.other.org"]
