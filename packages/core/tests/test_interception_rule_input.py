import pytest
from pydantic import ValidationError
from redcell_core.schemas import CreateInterceptionRuleInput


def test_regex_rule_that_cannot_compile_is_rejected():
    with pytest.raises(ValidationError, match="invalid regex"):
        CreateInterceptionRuleInput(pattern="rm -rf (/", pattern_type="regex", action="deny")


@pytest.mark.parametrize(("pattern", "pattern_type"), [(r"rm\s+-rf", "regex"), ("rm -rf (/", "literal")])
def test_valid_rules_are_accepted(pattern, pattern_type):
    assert CreateInterceptionRuleInput(pattern=pattern, pattern_type=pattern_type).pattern == pattern


def test_regex_rule_with_an_oversized_repeat_count_is_rejected():
    with pytest.raises(ValidationError, match="invalid regex"):
        CreateInterceptionRuleInput(pattern="a{4294967295}", pattern_type="regex", action="deny")
