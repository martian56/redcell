import pytest
from redcell_core.endpoints import clean_host, clean_name, clean_proxy_kind, clean_proxy_url


@pytest.mark.parametrize("host", ["1.2.3.4", "ops3.redcell.sh", "localhost", "my_box", "2001:db8::1", "fe80::1%eth0",
                                  "münchen.example", "a.example."])
def test_real_hosts_are_accepted(host):
    assert clean_host(f"  {host} ") == host


@pytest.mark.parametrize("host", ["", "  ", "bad host; id", "root@host", "host:22", "tcp://host", "host/path",
                                  "-host", "a..b", "999.1.1.1", "1.2.3", "$(id)", "h\nost", "fe80::1%a b", "x" * 254])
def test_other_text_is_not_a_host(host):
    with pytest.raises(ValueError, match="Host"):
        clean_host(host)


@pytest.mark.parametrize("url", ["http://p:8080", "https://proxy.example", "socks5://us1.proxy.pool:1080",
                                 "socks5h://10.0.0.1:1080", "http://user:p%40ss@host:3128", "10.8.0.9:3128",
                                 "http://[2001:db8::1]:8080"])
def test_proxy_addresses_are_accepted(url):
    assert clean_proxy_url(f" {url} ") == url


@pytest.mark.parametrize("url", ["", "notaurl", "http://", "http://bad host:80", "ftp://host:21", "host:notaport",
                                 "http://host:99999", "http://host:0", "http://[::1", "://host:1",
                                 "http://proxy.example:8080/\x7f", "http://[v1.foo]:80", "http://-\u00fc.example:80"])
def test_other_text_is_not_a_proxy_address(url):
    with pytest.raises(ValueError, match="URL"):
        clean_proxy_url(url)


def test_names_and_kinds():
    assert clean_name(" vps ", "Name") == "vps"
    with pytest.raises(ValueError, match="Label"):
        clean_name(" ", "Label")
    assert clean_proxy_kind("socks5") == "socks5"
    assert clean_proxy_kind(" http ") == "http"
    with pytest.raises(ValueError, match="Kind"):
        clean_proxy_kind("carrier pigeon")
