"""Collapsing re-fetched/re-read identical command output within a run (issue #328)."""

from redcell_core.engine.runner import _dedupe_command_output


def test_identical_output_becomes_a_pointer_note():
    seen: dict[str, str] = {}
    page = "<html>" + "x" * 600 + "</html>"
    first = _dedupe_command_output(seen, "curl http://t:8080/", page)
    assert first == page
    second = _dedupe_command_output(seen, "curl -s http://t:8080/", page)
    assert second.startswith("[identical")
    assert "curl http://t:8080/" in second
    assert "do not re-fetch" in second


def test_short_output_is_never_deduped():
    seen: dict[str, str] = {}
    assert _dedupe_command_output(seen, "id", "uid=0(root)") == "uid=0(root)"
    assert _dedupe_command_output(seen, "id", "uid=0(root)") == "uid=0(root)"


def test_distinct_outputs_pass_through():
    seen: dict[str, str] = {}
    a = "A" * 600
    b = "B" * 600
    assert _dedupe_command_output(seen, "cat a", a) == a
    assert _dedupe_command_output(seen, "cat b", b) == b


def test_byte_slices_are_distinct_and_not_deduped():
    seen: dict[str, str] = {}
    page = "y" * 1000
    _dedupe_command_output(seen, "cat f", page)
    sliced = _dedupe_command_output(seen, "cat f | tail -c 500", page[500:])
    assert sliced == page[500:]
