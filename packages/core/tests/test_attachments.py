"""Inline files get a resource policy that fits how the console and the API are deployed."""

import io
import zipfile

import pytest
from redcell_core.attachments import content_type_for, decode_text, docx_text, resource_policy, sniff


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
    assert decode_text(b"\xff\xfe" + b"\x00\xd8" * 16) is None


def test_short_utf16_text_with_a_cut_off_character_is_still_read():
    assert decode_text(b"\xff\xfe" + "open ports".encode("utf-16-le") + b"\x41") == "open ports\ufffd"


@pytest.mark.parametrize("encoding,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")])
def test_utf16_text_whose_bytes_look_like_an_mp4_is_still_text(encoding, bom):
    data = bom + b"\x00A"[::1 if encoding == "utf-16-be" else -1] + b"ftypmp42"
    assert content_type_for("scan.txt", "text/plain", data) == "text/plain"
    assert decode_text(data) == data[2:].decode(encoding)


def test_replacement_characters_that_are_really_in_the_file_are_not_errors():
    assert decode_text(b"\xff\xfe" + "\ufffd".encode("utf-16-le")) == "\ufffd"
    assert decode_text(("\ufffd" * 40).encode()) == "\ufffd" * 40
    assert decode_text(b"\xff" * 40) is None


@pytest.mark.parametrize(("head", "expected"), [
    (b"GIF89a", "image/gif"),
    (b"RIFF\0\0\0\0WEBP", "image/webp"),
    (b"RIFF\0\0\0\0WAVE", "audio/wav"),
    (b"\x1a\x45\xdf\xa3....webm", "video/webm"),
    (b"\x1a\x45\xdf\xa3matroska", "application/x-matroska"),
    (b"\0\0\0 ftypM4A ", "audio/mp4"),
    (b"\0\0\0 ftypisom", "video/mp4"),
    (b"ID3\x04", "audio/mpeg"),
    (b"\xff\xfb\x90", "audio/mpeg"),
    (b"<svg", None),
    (b"", None),
])
def test_sniff_reads_the_type_from_the_first_bytes(head, expected):
    assert sniff(head) == expected


def _docx(body: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", f"<w:document><w:body>{body}</w:body></w:document>")
    return buf.getvalue()


@pytest.mark.parametrize("tag", ["<w:br/>", "<w:br />", '<w:br w:type="page"/>', "<w:br></w:br>", "<w:cr/>"])
def test_docx_line_break_inside_a_paragraph_starts_a_new_line(tag):
    data = _docx(f"<w:p><w:r><w:t>one</w:t>{tag}<w:t>two</w:t></w:r></w:p><w:p><w:r><w:t>three</w:t></w:r></w:p>")
    assert docx_text(data) == "one\ntwo\nthree"


def test_docx_keeps_repeated_line_breaks_but_shortens_blank_paragraphs():
    breaks = _docx("<w:p><w:r><w:t>one</w:t><w:br/><w:br/><w:br/><w:t>two</w:t></w:r></w:p>")
    assert docx_text(breaks) == "one\n\n\ntwo"
    paragraphs = _docx("<w:p><w:r><w:t>one</w:t></w:r></w:p>" + "<w:p></w:p>" * 4 + "<w:p><w:r><w:t>two</w:t></w:r></w:p>")
    assert docx_text(paragraphs) == "one\n\ntwo"


def test_docx_text_reads_every_kind_of_character_reference():
    data = _docx(
        "<w:p><w:t>Don&apos;t scan &amp; AT&amp;T &lt;b&gt; &quot;x&quot; &#8217;&#x2019;</w:t></w:p>"
        "<w:p><w:t>write &amp;lt; for a tag</w:t></w:p>")
    assert docx_text(data) == "Don't scan & AT&T <b> \"x\" \u2019\u2019\nwrite &lt; for a tag"


@pytest.mark.parametrize(("reference", "shown"), [
    ("&#127;", "\x7f"), ("&#128;", "\x80"), ("&#x1F600;", "\U0001f600"), ("&#" + "0" * 4400 + "65;", "A"),
    ("&#0;", "\ufffd"), ("&#11;", "\ufffd"), ("&#xD800;", "\ufffd"), ("&#" + "9" * 4400 + ";", "\ufffd"),
    ("&copy;", "&copy;"),
])
def test_docx_character_references_follow_the_xml_rules(reference, shown):
    assert docx_text(_docx(f"<w:p><w:t>a{reference}b</w:t></w:p>")) == f"a{shown}b"
