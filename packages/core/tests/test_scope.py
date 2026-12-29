import pytest
from redcell_core.engine.scope import excluded_in_command, in_scope, is_destructive, is_excluded, target_host


def test_target_host_forms():
    assert target_host("https://app.example.com/path?q=1") == "app.example.com"
    assert target_host("app.example.com:8080") == "app.example.com"
    assert target_host("http://10.1.2.3:80") == "10.1.2.3"
    assert target_host("EXAMPLE.com.") == "example.com"
    assert target_host("[2001:db8::1]:8443") == "2001:db8::1"
    assert target_host("2001:db8::1") == "2001:db8::1"


def test_empty_scope_is_unrestricted():
    assert in_scope("anything.com", []) is True
    assert in_scope("10.0.0.1", None) is True


def test_exact_and_subdomain():
    scope = ["example.com"]
    assert in_scope("example.com", scope) is True
    assert in_scope("https://api.example.com", scope) is True
    assert in_scope("evil.com", scope) is False
    assert in_scope("notexample.com", scope) is False


def test_wildcard():
    scope = ["*.example.com"]
    assert in_scope("api.example.com", scope) is True
    assert in_scope("example.com", scope) is True
    assert in_scope("api.other.com", scope) is False


def test_cidr():
    scope = ["10.0.0.0/16"]
    assert in_scope("10.0.5.9", scope) is True
    assert in_scope("http://10.0.1.1:8080", scope) is True
    assert in_scope("10.1.0.1", scope) is False
    assert in_scope("example.com", scope) is False


def test_scope_entry_with_port_and_no_scheme():
    assert in_scope("http://example.com:8080", ["example.com:8080"]) is True
    assert in_scope("example.com", ["example.com:8080/app"]) is True
    assert in_scope("https://api.example.com", ["*.example.com:8443"]) is True
    assert in_scope("http://localhost:8081/x", ["localhost:8081"]) is True
    assert in_scope("10.0.0.5", ["10.0.0.5:8443"]) is True
    assert in_scope("http://[2001:db8::1]:8443/", ["[2001:db8::1]:8443"]) is True


def test_scope_entry_with_port_still_excludes_other_hosts():
    assert in_scope("notexample.com:8080", ["example.com:8080"]) is False
    assert in_scope("evil.com:8080", ["example.com:8080"]) is False
    assert in_scope("10.0.0.6:8443", ["10.0.0.5:8443"]) is False
    assert in_scope("http://[2001:db8::2]:8443/", ["[2001:db8::1]:8443"]) is False


def test_port_in_a_scope_entry_does_not_limit_the_port():
    assert in_scope("http://example.com:9000", ["http://example.com:8080"]) is True
    assert in_scope("http://example.com:9000", ["example.com:8080"]) is True


@pytest.mark.parametrize("target,entry", [
    ("[example.com]@evil.com", "example.com"),
    ("[10.0.0.5]evil.com", "10.0.0.5"),
    ("[2001:db8::1]@outside.example", "2001:db8::1"),
    ("[2001:db8::1]:80@outside.example", "2001:db8::1"),
    ("[example.com", "example.com"),
    ("http://[2001:db8::1]evil.com/", "2001:db8::1"),
    ("http://[example.com]/", "example.com"),
    ("http://[2001:db8::1", "2001:db8::1"),
])
def test_malformed_brackets_are_out_of_scope(target, entry):
    assert target_host(target) == ""
    assert in_scope(target, [entry]) is False


def test_malformed_scope_entry_is_skipped():
    assert in_scope("evil.com", ["http://[bad", "example.com"]) is False
    assert in_scope("example.com", ["http://[bad", "example.com"]) is True


def test_userinfo_with_a_colon_does_not_hide_the_real_host():
    assert in_scope("example.com:80@evil.com", ["example.com"]) is False


def test_ipv6_spellings_match_the_same_address():
    assert in_scope("http://[2001:0db8:0:0::1]:8443/", ["[2001:db8::1]:8443"]) is True
    assert in_scope("2001:db8::1", ["2001:0DB8:0::1"]) is True
    assert in_scope("2001:0db8:0::2", ["2001:db8::1"]) is False


def test_out_of_scope_when_unparseable():
    assert in_scope("", ["example.com"]) is False


def test_destructive_matches():
    assert is_destructive("rm -rf /")
    assert is_destructive("rm -rf /*")
    assert is_destructive("sudo rm -fr /etc")
    assert is_destructive("mkfs.ext4 /dev/sda1")
    assert is_destructive("dd if=/dev/zero of=/dev/sda")
    assert is_destructive(":(){ :|:& };:")
    assert is_destructive("shutdown -h now")


def test_destructive_allows_normal_commands():
    assert not is_destructive("nmap -sV 10.0.0.1")
    assert not is_destructive("rm -rf /tmp/scan-output")
    assert not is_destructive("curl -s https://target/api")
    assert not is_destructive("cat /etc/passwd")


def test_file_write_heredoc_body_is_not_destructive():
    assert not is_destructive(
        "cat > /tmp/work/exploit/second.py <<'PY'\n# reboot the ECU, then halt\nprint('shutdown')\nPY")
    assert not is_destructive("cat > /tmp/x <<'EOF'\nrm -rf /\nEOF")
    assert not is_destructive("tee /tmp/n <<'E'\nhalt the system\nE")


def test_heredoc_piped_to_shell_is_still_scanned():
    assert is_destructive("bash <<'EOF'\nrm -rf /\nEOF")
    assert is_destructive("sh <<EOF\nshutdown -h now\nEOF")


def test_a_range_must_sit_inside_one_allowed_network():
    allowed = ["10.0.0.0/25"]
    assert in_scope("10.0.0.0/25", allowed)
    assert in_scope("10.0.0.0/26", allowed)
    assert in_scope("10.0.0.64/26", allowed)
    assert not in_scope("10.0.0.0/8", allowed)
    assert not in_scope("10.0.0.0/24", allowed)
    assert not in_scope("10.0.0.5/24", allowed)
    assert not in_scope("10.0.1.0/26", allowed)


def test_a_range_is_not_covered_by_two_neighbouring_networks():
    assert not in_scope("10.0.0.0/24", ["10.0.0.0/25", "10.0.0.128/25"])


def test_single_address_entries_allow_only_that_address_as_a_range():
    assert in_scope("10.0.0.5/32", ["10.0.0.5"])
    assert not in_scope("10.0.0.4/31", ["10.0.0.5"])
    assert not in_scope("10.0.0.0/24", ["10.0.0.5"])
    assert not in_scope("10.0.0.0/24", ["example.com"])


def test_nmap_octet_ranges_are_checked_at_both_ends():
    allowed = ["10.0.0.0/25"]
    assert in_scope("10.0.0.1-50", allowed)
    assert in_scope("10.0.0.1,5,9", allowed)
    assert not in_scope("10.0.0.1-200", allowed)
    assert not in_scope("10.0.0.*", allowed)
    assert not in_scope("10.0.*.1", allowed)
    assert not in_scope("10.0.0-1.1", allowed)
    assert not in_scope("10.0.0.50-1", allowed)


def test_two_address_ranges_are_checked_at_both_ends():
    allowed = ["10.0.0.0/25"]
    assert in_scope("10.0.0.1-10.0.0.9", allowed)
    assert not in_scope("10.0.0.1-10.0.1.9", allowed)
    assert not in_scope("10.0.0.9-10.0.0.1", allowed)


def test_ipv6_ranges_follow_the_same_rule():
    assert in_scope("2001:db8::/64", ["2001:db8::/32"])
    assert not in_scope("2001:db8::/16", ["2001:db8::/32"])
    assert not in_scope("2001:db8::/64", ["10.0.0.0/8"])
    assert not in_scope("10.0.0.0/26", ["2001:db8::/32"])


def test_an_address_followed_by_a_broken_prefix_is_refused():
    assert not in_scope("10.0.0.0/8:80", ["10.0.0.0/25"])
    assert not in_scope("10.0.0.0/8x", ["10.0.0.0/25"])


def test_a_path_after_an_address_is_still_a_path():
    assert in_scope("10.0.0.5/admin", ["10.0.0.0/25"])
    assert in_scope("http://10.0.0.5/24/x", ["10.0.0.5"])
    assert in_scope("example.com/admin", ["example.com"])


def test_scope_entries_written_as_ranges_allow_what_they_cover():
    assert in_scope("10.0.0.7", ["10.0.0.1-9"])
    assert in_scope("10.0.0.2-4", ["10.0.0.1-9"])
    assert not in_scope("10.0.0.10", ["10.0.0.1-9"])
    assert in_scope("10.0.0.7", ["10.0.0.1-10.0.0.9"])


def test_an_open_ended_octet_range_runs_to_the_end_of_the_octet():
    allowed = ["10.0.0.0/25"]
    assert not in_scope("10.0.0.1-", allowed)
    assert not in_scope("10.0.0.-", allowed)
    assert not in_scope("10.0.0.-200", allowed)
    assert in_scope("10.0.0.-100", allowed)
    assert in_scope("10.0.0.1-", ["10.0.0.0/24"])


def test_a_network_written_with_a_dotted_mask_still_works():
    assert in_scope("10.0.0.5", ["10.0.0.0/255.255.255.0"])
    assert in_scope("10.0.0.5", ["10.0.0.0/0.0.0.255"])
    assert not in_scope("10.0.1.5", ["10.0.0.0/255.255.255.0"])
    assert not in_scope("10.0.0.0/255.0.0.0", ["10.0.0.0/25"])


def test_an_octet_range_entry_keeps_its_gaps():
    assert in_scope("10.0.0.1", ["10.0.0.1,9"])
    assert in_scope("10.0.0.9", ["10.0.0.1,9"])
    assert not in_scope("10.0.0.5", ["10.0.0.1,9"])
    assert not in_scope("10.0.0.1-9", ["10.0.0.1,9"])
    assert in_scope("10.0.7.1", ["10.0.*.1"])
    assert not in_scope("10.0.0.2", ["10.0.*.1"])
    assert not in_scope("10.0.0.0/24", ["10.0.*.1"])
    assert in_scope("10.0.3.0/24", ["10.0.1-5.*"])
    assert not in_scope("10.0.0.0/16", ["10.0.1-5.*"])
    assert in_scope("10.0.2.9-10.0.3.1", ["10.0.1-5.*"])


def test_a_range_across_two_blocks_is_compared_by_the_values_it_really_takes():
    assert in_scope("10.0.1.255-10.0.2.0", ["10.0.1-2.0,255"])
    assert not in_scope("10.0.1.254-10.0.2.0", ["10.0.1-2.0,255"])
    assert not in_scope("10.0.1.255-10.0.3.0", ["10.0.1-2.0,255"])


def test_exclusions_match_by_host_ignoring_ports_and_win_over_scope():
    assert is_excluded("admin.example.com", ["http://admin.example.com:8443/login"])
    assert is_excluded("https://admin.example.com:9000/api", ["admin.example.com:443"])
    assert is_excluded("api.admin.example.com:8080", ["admin.example.com:443"])
    assert is_excluded("https://sub.prod.example.com:9443", ["*.prod.example.com:8443"])
    assert is_excluded("http://[2001:db8::1]:9000/", ["[2001:db8::1]:8443"])
    assert not is_excluded("app.example.com", ["admin.example.com:443"])
    assert not is_excluded("notadmin.example.com", ["admin.example.com"])

    assert not in_scope("https://admin.example.com:9000", ["*.example.com", "admin.example.com"],
                        ["http://admin.example.com:8443"])
    assert in_scope("https://app.example.com:9000", ["*.example.com"], ["http://admin.example.com:8443"])
    assert not in_scope("admin.example.com", [], ["admin.example.com:443"])
    assert in_scope("app.example.com", [], ["admin.example.com:443"])


def test_exclusions_block_overlapping_ranges_and_encoded_ips():
    assert not in_scope("10.0.0.0/24", ["10.0.0.0/16"], ["10.0.0.5"])
    assert not in_scope("10.0.0.1-10", ["10.0.0.0/16"], ["10.0.0.5:8443"])
    assert in_scope("10.0.0.6-10", ["10.0.0.0/16"], ["10.0.0.5"])
    assert not in_scope("10.0.0.5", ["10.0.0.0/16"], ["10.0.0.0/24"])
    assert in_scope("10.0.1.5", ["10.0.0.0/16"], ["10.0.0.0/24"])
    assert not in_scope("http://167772165:9000/", ["10.0.0.0/16"], ["10.0.0.5:443"])
    assert not in_scope("::ffff:10.0.0.5", ["10.0.0.0/16"], ["10.0.0.5"])
    assert is_excluded("10.0.0.5", ["::ffff:10.0.0.0/120"])
    assert not is_excluded("10.0.1.5", ["::ffff:10.0.0.0/120"])
    assert is_excluded("::ffff:10.0.0.0/120", ["10.0.0.5"])
    assert not is_excluded("10.0.1.250-10.0.2.5", ["10.0.1.1-10"])
    assert not is_excluded("10.0.1.1-10", ["10.0.1.250-10.0.2.5"])
    assert is_excluded("10.0.1.250-10.0.2.5", ["10.0.2.1-10"])
    assert is_excluded("10.0.1.250-10.0.2.5", ["10.0.1.250"])
    assert is_excluded("10.0.1.250-10.0.2.5", ["10.0.2.5"])
    assert not is_excluded("10.0.1.250-10.0.2.5", ["10.0.2.6"])


def test_excluded_in_command_catches_bare_hosts_and_archive_tlds():
    assert excluded_in_command("nmap -p 443 intranet", ["intranet"]) == ["intranet"]
    assert excluded_in_command("nmap excluded.zip", ["excluded.zip"]) == ["excluded.zip"]
    assert excluded_in_command("curl excluded.zip", ["excluded.zip"]) == ["excluded.zip"]
    assert excluded_in_command("ssh root@intranet", ["intranet"]) == ["intranet"]
    assert excluded_in_command("curl --url=http://intranet:8080/x", ["intranet"]) == ["intranet"]
    assert excluded_in_command("curl -H 'Host: intranet' http://10.0.0.5/", ["intranet"]) == ["intranet"]
    assert excluded_in_command("nmap -p 443 [2001:db8::1]:8443", ["[2001:db8::1]:443"]) == ["2001:db8::1"]
    assert excluded_in_command("cat /tmp/intranet", ["intranet"]) == []
    assert excluded_in_command("curl https://app.example.com/files/backup.zip", ["excluded.zip"]) == []
