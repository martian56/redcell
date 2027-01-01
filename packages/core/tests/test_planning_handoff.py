from types import SimpleNamespace

import pytest
from redcell_core.engine.planning.handoff import HANDOFF_MAX, handoff_text


def message(role: str, text: str | None) -> SimpleNamespace:
    return SimpleNamespace(role=role, text=text)


def test_handoff_text_lists_the_summary_and_the_messages_in_order():
    messages = [message("operator", "hi"), message("assistant", " ok ")]
    assert handoff_text({"start_summary": " Test shop "}, messages) == (
        "Planner summary: Test shop\nOperator: hi\nPlanner: ok")


@pytest.mark.parametrize("text", [None, "", "  \n "])
def test_handoff_text_leaves_out_messages_without_text(text):
    messages = [message("operator", text), message("assistant", "ok"), message("assistant", text)]
    assert handoff_text({}, messages) == "Planner: ok"


@pytest.mark.parametrize("state", [{}, {"start_summary": None}, {"start_summary": "  "}])
def test_handoff_text_is_empty_without_a_summary_and_messages(state):
    assert handoff_text(state, []) == ""


def test_handoff_text_keeps_the_end_of_a_long_chat():
    text = handoff_text({}, [message("operator", "a" * 6990 + "0123456789")])
    assert len(text) == HANDOFF_MAX == 6000
    assert text == "a" * 5990 + "0123456789"
