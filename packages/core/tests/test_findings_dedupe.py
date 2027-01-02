"""Restated findings are matched by asset+port location (issue #329)."""

from redcell_core.repositories import findings as findings_repo


class TestCanonicalLocation:
    def test_loopback_aliases_collapse(self):
        c = findings_repo.canonical_location
        assert c("localhost:6379") == c("127.0.0.1:6379")
        assert c("http://localhost:8081/x/") == c("https://127.0.0.1:8081/x")
        assert c("[::1]:6379") == c("127.0.0.1:6379")
        assert c("::1") == "127.0.0.1"
        assert c("::1") == c("localhost") == c("127.0.0.1")
        assert c("::1/admin/") == c("http://localhost/admin")
        assert c("::1?at=12:34") == c("localhost?at=12:34") == "127.0.0.1?at=12:34"

    def test_colons_after_the_host_do_not_hide_a_loopback_alias(self):
        c = findings_repo.canonical_location
        assert c("http://localhost:8080?at=12:34") == "127.0.0.1:8080?at=12:34"
        assert c("localhost:8080#a:b") == "127.0.0.1:8080#a:b"
        assert c("localhost:8080 (header x: y)") == "127.0.0.1:8080 (header x: y)"

    def test_distinct_hosts_stay_distinct(self):
        c = findings_repo.canonical_location
        assert c("10.0.0.5:8080") != c("10.0.0.6:8080")
        assert c("localhost:6379") != c("localhost:6380")
        assert c("2001:db8::1") == "2001:db8::1"

    def test_blank_is_empty(self):
        assert findings_repo.canonical_location(None) == ""
        assert findings_repo.canonical_location("  ") == ""
