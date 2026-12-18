"""Probing the execution environment for installed tools (issue #364 follow-up)."""

from redcell_core.engine.runner import _PROBE_TOOLS, _parse_tool_probe


def test_parse_keeps_only_present_tools_in_catalog_order():
    out = "redis-cli\nnmap\nsmbclient\n"
    assert _parse_tool_probe(out, _PROBE_TOOLS) == ["nmap", "smbclient", "redis-cli"]


def test_parse_ignores_blank_lines_and_unknown_names():
    out = "\n nmap \n\nbogustool\nnetexec\n"
    assert _parse_tool_probe(out, _PROBE_TOOLS) == ["nmap", "netexec"]


def test_empty_probe_is_empty_catalog():
    assert _parse_tool_probe("", _PROBE_TOOLS) == []


def test_probe_list_covers_the_enumeration_tools():
    for t in ("smbclient", "enum4linux", "netexec", "nmap", "redis-cli"):
        assert t in _PROBE_TOOLS
