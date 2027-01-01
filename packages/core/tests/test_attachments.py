"""Inline files get a resource policy that fits how the console and the API are deployed."""

import io
import zipfile

import pytest
from redcell_core.attachments import content_type_for, docx_text, resource_policy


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


_WEBM = b"\x1a\x45\xdf\xa3....webm"


@pytest.mark.parametrize(("filename", "content_type", "head", "voice", "expected"), [
    ("r.webm", "audio/webm", _WEBM, False, "audio/webm"),
    ("r.webm", "video/webm", _WEBM, True, "audio/webm"),
    ("r.webm", "video/webm", _WEBM, False, "video/webm"),
    ("x.png", "image/png", b"<svg", False, "application/octet-stream"),
    ("x.pdf", None, b"no", False, "application/octet-stream"),
    ("x.png", "text/plain", b"\x89PNG\r\n\x1a\n", False, "image/png"),
    ("a.html", "text/html; charset=utf-8", b"<html", False, "text/html"),
])
def test_the_stored_type_follows_the_bytes_and_then_the_browser(filename, content_type, head, voice, expected):
    assert content_type_for(filename, content_type, head, voice=voice) == expected
