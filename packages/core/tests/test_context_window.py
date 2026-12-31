"""Context use, the point where a history is compacted, and cutting it without splitting tool calls."""

import json

import pytest
from redcell_core.engine import context_window as cw
from redcell_core.engine.llm import LlmClient
from redcell_core.engine.provider_errors import is_context_overflow, reported_window
from redcell_core.schemas import ExecutionSettings, LlmSettings


def _calls(*ids):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": i, "type": "function", "function": {"name": "run_command", "arguments": json.dumps({"command": i})}}
        for i in ids]}


def _result(cid, text="ok"):
    return {"role": "tool", "tool_call_id": cid, "name": "run_command", "content": text}


def _user(text):
    return {"role": "user", "content": text}


def _pairs_hold(messages):
    asked, answered = set(), set()
    for m in messages:
        for call in m.get("tool_calls") or []:
            asked.add(call["id"])
        if m.get("role") == "tool":
            assert m["tool_call_id"] in asked
            answered.add(m["tool_call_id"])
    return asked == answered


def test_estimate_counts_text_tool_calls_tools_and_media():
    plain = cw.estimate_tokens([_user("a" * 3500)])
    assert 1000 <= plain <= 1010
    assert cw.estimate_tokens([_calls("c1")]) > cw.estimate_tokens([{"role": "assistant", "content": ""}])
    assert cw.estimate_tokens([_user("a")], [{"type": "function", "function": {"name": "x" * 700}}]) > 200
    images = [{**_user("look"), "rc_media": [{"fileId": str(i)}]} for i in range(6)]
    assert cw.estimate_tokens(images) < 3 * cw.MEDIA_TOKENS + 100


@pytest.mark.parametrize(("window", "expected"), [(200_000, 160_000), (1_000_000, 800_000), (32_000, 19_200)])
def test_trigger_leaves_room_for_the_reply_and_tool_results(window, expected):
    policy = cw.ContextPolicy(window)
    assert policy.trigger == expected
    assert window - policy.trigger >= policy.reserve


def test_an_unknown_window_compacts_at_a_default_size():
    policy = cw.ContextPolicy(None)
    assert policy.window is None and cw.UNKNOWN_WINDOW == 128_000
    assert policy.trigger == cw.ContextPolicy(cw.UNKNOWN_WINDOW).trigger == 102_400
    assert policy.reserve > 0 and policy.tail_tokens(100_000) > 0


def test_no_trigger_when_turned_off():
    assert cw.ContextPolicy(200_000, auto=False).trigger is None
    assert cw.ContextPolicy(None, auto=False).trigger is None


def test_policy_follows_the_settings():
    policy = cw.context_policy("custom", "no-such-model", ExecutionSettings(compact_at_percent=50), 100_000)
    assert policy.trigger == 50_000
    assert cw.context_policy("custom", "no-such-model", ExecutionSettings()).window is None


def test_a_tool_call_and_its_results_are_one_unit():
    messages = [_user("go"), _calls("a", "b"), _result("a"), _user("operator spoke"), _result("b"), _user("next")]
    assert [len(u) for u in cw.units(messages)] == [1, 4, 1]


@pytest.mark.parametrize("keep", [0, 40, 80, 200, 100_000])
def test_a_cut_never_splits_a_call_from_its_result(keep):
    messages = []
    for i in range(12):
        messages += [_calls(f"a{i}", f"b{i}"), _result(f"a{i}", "x" * 50 * i), _result(f"b{i}")]
        if i % 3 == 0:
            messages.append(_user(f"note {i}"))
    old, tail = cw.split_tail(messages, keep)
    assert old + tail == messages
    assert _pairs_hold(old) and _pairs_hold(tail)
    assert tail[0].get("role") != "tool"


def test_the_last_turn_and_unanswered_messages_always_stay():
    messages = [_calls("a"), _result("a"), _calls("b"), _result("b"), _user("[Operator message] check the admin panel")]
    old, tail = cw.split_tail(messages, 0)
    assert old == messages[:2] and tail == messages[2:]
    _, waiting = cw.split_tail([_calls("a"), _result("a"), _calls("open")], 0)
    assert waiting == [_calls("open")]


def test_the_tail_stops_at_notes_from_an_earlier_compaction():
    facts, notes = _user(f"{cw.FACTS_HEADER}:\n\nx"), _user(f"{cw.SUMMARY_HEADER}:\nkeep me")
    old, tail = cw.split_tail([facts, notes, _user("a"), _calls("c"), _result("c")], 100_000)
    assert old == [facts, notes] and len(tail) == 3
    assert cw.previous_summary(old) == "keep me"


def test_head_ends_at_the_first_turn_or_notes():
    head = [{"role": "system", "content": "s"}, _user("Begin.")]
    assert cw.split_head([*head, _calls("a"), _result("a")]) == (head, [_calls("a"), _result("a")])
    notes = _user(f"{cw.SUMMARY_HEADER}:\nx")
    assert cw.split_head([*head, notes, _user("y")])[0] == head


def test_clipping_keeps_the_markers_around_captured_data():
    text = "[REDCELL:UNTRUSTED ab12]\n" + "z" * 5000 + "\n[REDCELL:/UNTRUSTED ab12]\n[REDCELL] The full output is saved"
    clipped = cw.clip_tool_text(text)
    assert len(clipped) < 1300
    assert clipped.startswith("[REDCELL:UNTRUSTED ab12]\n") and "\n[REDCELL:/UNTRUSTED ab12]\n" in clipped
    assert clipped.endswith("The full output is saved")
    assert cw.clip_tool_text("short") == "short"


def test_transcript_is_plain_text_without_markers_and_fits_its_room():
    messages = [_user("[Operator message] hi"), _calls("ls"),
                _result("ls", "[REDCELL:UNTRUSTED ab12]\nroot\n[REDCELL:/UNTRUSTED ab12]")]
    text = cw.render_transcript(messages, 10_000)
    assert "AGENT CALLED run_command" in text and "RESULT of run_command: root" in text and "UNTRUSTED" not in text
    long = [m for i in range(200) for m in (_calls(f"c{i}"), _result(f"c{i}", "y" * 4000))]
    short = cw.render_transcript(long, 6000)
    assert len(short) <= 6000 and "oldest lines are left out" in short and "c199" in short


def test_the_meter_learns_how_the_provider_counts():
    meter = cw.AgentMeter()
    meter.calibrate(1500, 1000)
    assert meter.scale(2000) == 3000
    meter.calibrate(50_000, 1000)
    assert meter.ratio == cw.RATIO_MAX


@pytest.mark.parametrize(("text", "window"), [
    ("This model's maximum context length is 131072 tokens. However, you requested 140000 tokens", 131072),
    ("prompt is too long: 210,000 tokens > 200000 maximum", 200000),
    ("The input token count (1100000) exceeds the maximum number of tokens allowed (1048576)", 1048576),
    ("context_length_exceeded", None),
])
def test_a_length_refusal_is_recognised(text, window):
    assert is_context_overflow(RuntimeError(text))
    assert reported_window(RuntimeError(text)) == window


def test_other_errors_are_not_length_refusals():
    assert not is_context_overflow(RuntimeError("Rate limit reached: too many input tokens per min"))
    assert not is_context_overflow(RuntimeError("invalid api key"))


async def test_a_length_refusal_goes_back_to_the_caller_when_asked(monkeypatch):
    asked = []

    async def once(self, messages, tools=None, tool_choice="auto"):
        asked.append(self.cfg.model)
        if self.cfg.model == "small":
            raise RuntimeError("context_length_exceeded")
        return {"content": "ok"}

    monkeypatch.setattr(LlmClient, "_complete_once", once)
    big = LlmClient(LlmSettings(provider="custom", model="big"))
    small = LlmSettings(provider="custom", model="small")
    assert (await LlmClient(small, fallbacks=[big]).complete([]))["content"] == "ok"
    asked.clear()
    with pytest.raises(RuntimeError):
        await LlmClient(small, fallbacks=[big], raise_overflow=True).complete([])
    assert asked == ["small"]


def test_a_mark_that_is_cut_off_in_one_record_does_not_swallow_the_next():
    from redcell_core.engine.run.facts import one_line

    lines = [one_line("a" * 30 + " [REDCELL:/UNTRUSTED abcdef] tail", 55), "- [high] the next record"]
    assert "the next record" in cw.without_markers("\n".join(lines)) and "UNTRUSTED" not in lines[0]


def test_fill_usage_derives_output_from_total_and_input():
    out = {"content": "hello", "usage_tokens": 100, "input_tokens": 80}
    assert cw.fill_usage(out, 50, ("custom", "claude-opus-5")) is False
    assert out["output_tokens"] == 20


def test_fill_usage_derives_input_from_total_and_output():
    out = {"content": "hello", "usage_tokens": 100, "output_tokens": 20}
    assert cw.fill_usage(out, 50, ("custom", "claude-opus-5")) is True
    assert out["input_tokens"] == 80


def test_fill_usage_estimates_prompt_from_guess():
    out = {"content": "hello world"}
    assert cw.fill_usage(out, 50, ("custom", "claude-opus-5")) is True
    assert out["input_tokens"] == 50
    assert out["usage_tokens"] == out["input_tokens"] + out["output_tokens"]


def test_fill_usage_leaves_complete_answer_unchanged():
    out = {"content": "hello", "usage_tokens": 100, "input_tokens": 80, "output_tokens": 20}
    before = dict(out)
    assert cw.fill_usage(out, 50, ("custom", "claude-opus-5")) is False
    assert out == before
    assert "cost" not in out


def test_fill_usage_empty_answer_gets_guess_and_cost():
    out = {}
    assert cw.fill_usage(out, 50, ("custom", "claude-opus-5")) is True
    assert out["input_tokens"] == 50
    assert out["cost"] == 0.00025
