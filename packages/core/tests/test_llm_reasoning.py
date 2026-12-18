"""Capturing the model's reasoning trace from a completion (reasoning visibility)."""

from redcell_core.engine.llm import _reasoning


class _Msg:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_reads_reasoning_content_attr():
    assert _reasoning(_Msg(reasoning_content="step 1, step 2")) == "step 1, step 2"


def test_reads_reasoning_fallback():
    assert _reasoning(_Msg(reasoning="because X")) == "because X"


def test_reads_from_dict():
    assert _reasoning({"reasoning_content": "  thinking  "}) == "thinking"


def test_absent_is_empty():
    assert _reasoning(_Msg(content="hi")) == ""
    assert _reasoning({"content": "hi"}) == ""
    assert _reasoning(_Msg(reasoning_content="")) == ""
    assert _reasoning(_Msg(reasoning_content=None)) == ""
