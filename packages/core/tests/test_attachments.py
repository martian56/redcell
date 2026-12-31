"""Inline files get a resource policy that fits how the console and the API are deployed."""

import pytest
from redcell_core.attachments import content_type_for, decode_text, resource_policy


def test_resource_policy_follows_the_deployment():
    assert resource_policy("https://redcell.acme.io", ["https://redcell.acme.io"]) == "same-origin"
    assert resource_policy("https://redcell.acme.io:443", ["https://redcell.acme.io"]) == "same-origin"
    assert resource_policy("http://localhost:8080", ["http://localhost:5183"]) == "same-site"
    assert resource_policy("https://api.acme.io", ["https://console.acme.io"]) == "same-site"
    assert resource_policy("https://api.acme.co.uk", ["https://app.acme.co.uk"]) == "same-site"
    assert resource_policy("https://api.acme.io", ["https://console.other.io"]) == "cross-origin"
    assert resource_policy("http://api.acme.io", ["https://console.acme.io"]) == "cross-origin"
    assert resource_policy("http://10.0.0.5:8080", ["http://10.0.0.5:5183"]) == "same-site"
    assert resource_policy("https://redcell.acme.io", []) == "same-origin"
    assert resource_policy("https://redcell.acme.io", ["not a url"]) == "same-origin"


@pytest.mark.parametrize("encoding,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")])
def test_utf16_text_is_read_as_text(encoding, bom):
    data = bom + "open ports".encode(encoding)
    assert content_type_for("scan.txt", "text/plain", data) == "text/plain"
    assert decode_text(data) == "open ports"


def test_mp3_and_binary_data_are_unchanged():
    assert content_type_for("a.mp3", None, b"\xff\xfb\x90") == "audio/mpeg"
    assert decode_text(b"\x01\x00\x02\x00") is None


def test_binary_data_that_starts_like_utf16_is_not_text():
    assert decode_text(b"\xff\xfe" + b"\x00" * 64) is None
    assert decode_text(b"\xff\xfe\x00\x00" + "open ports".encode("utf-32-le")) is None
    assert decode_text(b"\xff\xfe" + b"\x00\xd8" * 64) is None
