"""Inline files get a resource policy that fits how the console and the API are deployed."""

import io
import zipfile

from redcell_core.attachments import docx_text, resource_policy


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


def test_docx_text_reads_every_kind_of_character_reference():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", (
            "<w:document><w:p><w:t>Don&apos;t scan &amp; AT&amp;T &lt;b&gt; &quot;x&quot; &#8217;&#x2019;</w:t></w:p>"
            "<w:p><w:t>write &amp;lt; for a tag</w:t></w:p></w:document>"))
    assert docx_text(buf.getvalue()) == "Don't scan & AT&T <b> \"x\" \u2019\u2019\nwrite &lt; for a tag"
