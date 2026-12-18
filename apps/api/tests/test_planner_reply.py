"""The planner answers a question instead of only emitting the canned draft line (issue #345)."""

import asyncio

from app.routers.ai import _DRAFTED_REPLY, _answer_question


class _FakeLlm:
    def __init__(self, content: str = "", fail: bool = False):
        self.content = content
        self.fail = fail
        self.calls = 0

    async def complete(self, messages, tools=None, tool_choice="auto"):
        self.calls += 1
        if self.fail:
            raise RuntimeError("model down")
        return {"role": "assistant", "content": self.content}


def test_question_is_answered_above_the_draft_line():
    llm = _FakeLlm(content="Yes. Tell Ridgeline the window and source IPs before the test runs.")
    out = asyncio.run(
        _answer_question(llm, [{"role": "user", "content": "Do I need to tell Ridgeline before this runs?"}])
    )
    assert out.startswith("Yes. Tell Ridgeline")
    assert _DRAFTED_REPLY in out
    assert llm.calls == 1


def test_statement_keeps_the_draft_line_without_calling_the_model():
    llm = _FakeLlm(content="should not be used")
    out = asyncio.run(_answer_question(llm, [{"role": "user", "content": "Weekends only, leave the site out."}]))
    assert out == _DRAFTED_REPLY
    assert llm.calls == 0


def test_model_failure_falls_back_to_the_draft_line():
    llm = _FakeLlm(fail=True)
    out = asyncio.run(_answer_question(llm, [{"role": "user", "content": "Is that in scope?"}]))
    assert out == _DRAFTED_REPLY


def test_empty_answer_falls_back_to_the_draft_line():
    llm = _FakeLlm(content="   ")
    out = asyncio.run(_answer_question(llm, [{"role": "user", "content": "Anything else I should know?"}]))
    assert out == _DRAFTED_REPLY
