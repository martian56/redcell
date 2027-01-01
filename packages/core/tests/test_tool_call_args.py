import pytest
from redcell_core.engine.run.support import parse_tool_args


@pytest.mark.parametrize(("raw", "args"), [
    ({"a": 1}, {"a": 1}),
    ('{"target": "10.0.0.5"}', {"target": "10.0.0.5"}),
    (None, {}),
    ("", {}),
    ("  ", {}),
    ("null", {}),
])
def test_valid_arguments_are_returned(raw, args):
    assert parse_tool_args(raw) == (args, None)


@pytest.mark.parametrize("raw", ["[1]", "3"])
def test_arguments_must_be_an_object(raw):
    assert parse_tool_args(raw) == ({}, "its arguments must be a JSON object with named fields")


def test_cut_off_arguments_are_reported():
    args, problem = parse_tool_args('{"target": "10.0.0.5"')
    assert args == {}
    assert problem.startswith("its arguments are not valid JSON")
    assert problem.endswith("they may have been cut off")
