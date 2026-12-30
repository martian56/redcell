"""Compacting an agent's conversation: when it happens, what is kept, and what happens when a call fails."""

import asyncio
import json

import pytest
from redcell_core import steer
from redcell_core.engine import context_window as cw
from redcell_core.engine.run import compaction
from redcell_core.engine.runner import LiveRunner

SMALL_WINDOW = 20_000


class _Bus:
    def __init__(self):
        self.sent = []

    async def publish_json(self, channel, payload):
        self.sent.append((channel, payload))


class _Llm:
    """Answers summary requests with notes and everything else with a tool call."""

    def __init__(self, notes="1. Tried and failed: sqli on /login, filtered.", refuse=0, usage=True):
        self.notes, self.refuse, self.usage = notes, refuse, usage
        self.seen, self.summaries = [], []

    async def complete(self, messages, tools=None, tool_choice="auto"):
        if messages[0]["content"] == compaction.SUMMARY_SYSTEM:
            self.summaries.append(messages)
            if isinstance(self.notes, Exception):
                raise self.notes
            return {"role": "assistant", "content": self.notes, "input_tokens": 900, "output_tokens": 100,
                    "usage_tokens": 1000, "cost": 0.01}
        if self.refuse:
            self.refuse -= 1
            raise RuntimeError("This model's maximum context length is 16000 tokens. You sent more.")
        self.seen.append(list(messages))
        out = {"role": "assistant", "content": "thinking"}
        if self.usage:
            size = cw.estimate_tokens(messages, tools)
            out |= {"input_tokens": size, "output_tokens": 50, "usage_tokens": size + 50, "cost": 0.02}
        return out


def _turn(i, size=1500):
    return [{"role": "assistant", "content": f"step {i}", "tool_calls": [
                {"id": f"c{i}", "type": "function", "function": {"name": "delegate", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": f"c{i}", "name": "delegate", "content": f"result {i} " + "x" * size}]


def _history(turns, size=1500):
    return [{"role": "system", "content": "You are the orchestrator."}, {"role": "user", "content": "Begin."},
            *[m for i in range(turns) for m in _turn(i, size)]]


def make_runner(monkeypatch, llm=None, window=SMALL_WINDOW):
    r = LiveRunner(_Bus(), "run-compact")
    r.llm = llm or _Llm()
    r.events, r.records, r.booked, r.asked = [], [], [], None
    r._windows = {("", ""): window} if window else None

    async def event(source, typ, text):
        r.events.append((source, typ, text))

    async def facts(agent, role, room, agent_id=""):
        return "Findings on record: f-1 SQL injection"

    async def record(done, trigger, focus, meter, policy):
        r.records.append((done, trigger, focus, meter.name))

    async def book(out, source):
        r.booked.append((source, dict(out)))

    async def previous():
        return None

    async def take(run_id):
        asked, r.asked = r.asked, None
        return asked

    async def same_settings():
        return None

    async def steps(meter, earlier):
        return (earlier + "\nlast steps").strip()

    monkeypatch.setattr(r, "_event", event)
    monkeypatch.setattr(r, "_context_facts", facts)
    monkeypatch.setattr(r, "_record_compaction", record)
    monkeypatch.setattr(r, "_book_usage", book)
    monkeypatch.setattr(r, "_previous_run_context", previous)
    monkeypatch.setattr(r, "_recent_steps", steps)
    monkeypatch.setattr(r, "_follow_settings", same_settings)
    monkeypatch.setattr(steer, "take_compact", take)
    return r


def _pairs_hold(messages):
    asked = [c["id"] for m in messages for c in m.get("tool_calls") or []]
    return asked == [m["tool_call_id"] for m in messages if m.get("role") == "tool"]


async def test_a_short_history_is_left_alone(monkeypatch):
    r = make_runner(monkeypatch)
    history = _history(3)
    _, kept = await r._complete_in_context(history, [])
    assert kept == history and not r.records


async def test_a_long_history_is_compacted_before_the_call(monkeypatch):
    r = make_runner(monkeypatch)
    history = _history(60)
    _, kept = await r._complete_in_context(history, [])
    done, trigger, _, name = r.records[0]
    assert (trigger, done.method, name) == ("auto", "summary", "orchestrator")
    assert done.after < done.before and done.after < SMALL_WINDOW * 0.6
    assert r.llm.seen[0] == kept and _pairs_hold(kept)
    text = json.dumps(kept)
    assert "SQL injection" in text and "sqli on /login" in text
    assert kept[-2:] == history[-2:]
    assert "AUTHORIZED" in text.upper() and r._untrusted_directive() in [m["content"] for m in kept]


async def test_old_tool_outputs_are_shortened_first_without_a_model_call(monkeypatch):
    r = make_runner(monkeypatch, window=100_000)
    history = _history(30, size=12_000)
    _, kept = await r._complete_in_context(history, [])
    assert r.records[0][0].method == "clip" and not r.llm.summaries
    assert len(kept) == len(history) and _pairs_hold(kept)


async def test_the_notes_of_an_earlier_compaction_are_folded_in(monkeypatch):
    r = make_runner(monkeypatch)
    _, kept = await r._complete_in_context(_history(60), [])
    r.llm.notes = "second notes"
    _, again = await r._complete_in_context([*kept, *[m for i in range(100, 160) for m in _turn(i)]], [])
    assert "sqli on /login" in r.llm.summaries[1][-1]["content"]
    assert sum(cw.is_context_message(m) for m in again) == 2
    assert "second notes" in json.dumps(again) and "sqli on /login" not in json.dumps(again)


async def test_a_failed_summary_falls_back_to_the_records(monkeypatch):
    r = make_runner(monkeypatch, llm=_Llm(notes=RuntimeError("provider down")))
    out, kept = await r._complete_in_context(_history(60), [])
    done = r.records[0][0]
    assert out["content"] == "thinking" and done.method == "facts" and "provider down" in done.note
    assert "SQL injection" in json.dumps(kept) and "last steps" in json.dumps(kept)


async def test_a_refused_call_is_compacted_and_tried_once_more(monkeypatch):
    r = make_runner(monkeypatch, llm=_Llm(refuse=1), window=None)
    out, kept = await r._complete_in_context(_history(40), [])
    assert out["content"] == "thinking" and r.records[0][1] == "overflow" and len(r.llm.seen) == 1
    assert r._windows == {("", ""): 16000} and _pairs_hold(kept)


async def test_a_second_refusal_is_raised(monkeypatch):
    r = make_runner(monkeypatch, llm=_Llm(refuse=2), window=None)
    with pytest.raises(RuntimeError, match="maximum context length"):
        await r._complete_in_context(_history(40), [])
    assert len(r.records) == 1


async def test_other_errors_are_not_retried(monkeypatch):
    r = make_runner(monkeypatch)

    async def broken(messages, tools, source="orchestrator"):
        raise RuntimeError("invalid api key")

    monkeypatch.setattr(r, "_complete", broken)
    with pytest.raises(RuntimeError, match="invalid api key"):
        await r._complete_in_context(_history(3), [])
    assert not r.records


async def test_the_operator_can_compact_early_and_name_a_focus(monkeypatch):
    r = make_runner(monkeypatch, window=1_000_000)
    r.asked = {"focus": "the notes about the admin panel"}
    _, kept = await r._complete_in_context(_history(60), [])
    done, trigger, focus, _ = r.records[0]
    assert trigger == "manual" and focus == "the notes about the admin panel" and done.method == "summary"
    assert "the notes about the admin panel" in r.llm.summaries[0][-1]["content"]
    assert len(kept) < 121


async def test_a_request_with_nothing_to_compact_says_so(monkeypatch):
    r = make_runner(monkeypatch)
    r.asked = {"focus": ""}
    history = _history(1, size=10)
    _, kept = await r._complete_in_context(history, [])
    assert kept == history and "nothing to compact" in r.events[0][2]


async def test_auto_compact_can_be_turned_off(monkeypatch):
    r = make_runner(monkeypatch)
    r._exec_settings = compaction.ExecutionSettings(auto_compact=False)
    _, kept = await r._complete_in_context(_history(60), [])
    assert not r.records and len(kept) == 122


async def test_a_history_that_cannot_shrink_is_reported_once(monkeypatch):
    r = make_runner(monkeypatch, window=8000)
    history = [{"role": "system", "content": "s " * 12_000}, {"role": "user", "content": "Begin."}, *_turn(1, 10)]
    for _ in range(3):
        await r._complete_in_context(history, [])
    assert [e for e in r.events if "little left to compact" in e[2]] and len(r.events) == 1


async def test_a_call_without_usage_is_estimated(monkeypatch):
    r = make_runner(monkeypatch, llm=_Llm(usage=False))
    await r._complete(_history(3), [])
    out = r.booked[0][1]
    assert out["context"]["estimated"] is True and out["context"]["tokens"] > 1000
    assert out["usage_tokens"] == out["input_tokens"] + out["output_tokens"]


async def test_reported_usage_is_not_an_estimate(monkeypatch):
    r = make_runner(monkeypatch)
    await r._complete(_history(3), [])
    context = r.booked[0][1]["context"]
    assert context["estimated"] is False and context["window"] == SMALL_WINDOW


async def test_each_executor_keeps_its_own_meter_and_ignores_the_operator_request(monkeypatch):
    r = make_runner(monkeypatch)
    r.asked = {"focus": ""}

    async def executor(name):
        cw.agent_meter.set(cw.AgentMeter(agent_id=name, name=name, role="executor"))
        head = [{"role": "system", "content": f"You are {name}."},
                {"role": "user", "content": "Current engagement state (old)"}, {"role": "user", "content": "Start."}]
        _, kept = await r._complete_in_context([*head, *_history(60)[2:]], [], source=name)
        return kept

    first, second = await asyncio.gather(executor("recon"), executor("web"))
    assert first[0]["content"] == "You are recon." and second[0]["content"] == "You are web."
    assert "Current engagement state (old)" not in json.dumps([first, second])
    assert {rec[3] for rec in r.records} == {"recon", "web"} and r.asked is not None
    assert r._meter().name == "orchestrator"


async def test_captured_data_stays_marked_in_the_summary_request(monkeypatch):
    r = make_runner(monkeypatch)
    await r._complete_in_context(_history(60), [])
    system, directive, request = r.llm.summaries[0]
    assert r._nonce in directive["content"]
    body = request["content"]
    assert body.index(f"[REDCELL:UNTRUSTED {r._nonce}]") < body.index("result 0") < body.index("[REDCELL:/UNTRUSTED")


def _batch(count, size):
    calls = [{"id": f"n{i}", "type": "function", "function": {"name": "run_command", "arguments": "{}"}}
             for i in range(count)]
    return [{"role": "assistant", "content": "all at once", "tool_calls": calls},
            *[{"role": "tool", "tool_call_id": f"n{i}", "name": "run_command", "content": f"new {i} " + "z" * size}
              for i in range(count)]]


async def test_results_the_model_has_not_read_are_not_shortened_on_request(monkeypatch):
    r = make_runner(monkeypatch, window=1_000_000)
    r.asked = {"focus": ""}
    history = [*_history(0), *_batch(5, 9000)]
    _, kept = await r._complete_in_context(history, [])
    assert kept == history and not r.records and "nothing to compact" in r.events[0][2]


async def test_the_newest_results_survive_when_older_ones_make_enough_room(monkeypatch):
    r = make_runner(monkeypatch)
    history = [*_history(40), *_batch(3, 6000)]
    _, kept = await r._complete_in_context(history, [])
    assert r.records[0][0].method == "summary" and kept[-4:] == history[-4:]


async def test_the_newest_results_are_shortened_when_they_alone_do_not_fit(monkeypatch):
    r = make_runner(monkeypatch)
    history = [*_history(2), *_batch(6, 12_000)]
    _, kept = await r._complete_in_context(history, [])
    assert r.records[0][0].after < SMALL_WINDOW * 0.8 and _pairs_hold(kept)


@pytest.mark.parametrize("reported, tokens, total", [
    ({"usage_tokens": 1200, "input_tokens": 1000}, (1000, 200), 1200),
    ({"usage_tokens": 1200, "input_tokens": 1000, "output_tokens": 150}, (1000, 150), 1200),
])
async def test_missing_output_tokens_follow_from_the_total(monkeypatch, reported, tokens, total):
    r = make_runner(monkeypatch)
    out = {"role": "assistant", "content": "an answer", **reported}
    r._measure(out, _history(1), [], r.llm)
    assert (out["input_tokens"], out["output_tokens"]) == tokens and out["usage_tokens"] == total


async def test_missing_output_tokens_are_estimated_when_the_total_does_not_tell(monkeypatch):
    r = make_runner(monkeypatch)
    out = {"role": "assistant", "content": "word " * 100, "usage_tokens": 1000, "input_tokens": 1000}
    r._measure(out, _history(1), [], r.llm)
    assert out["output_tokens"] > 50 and out["usage_tokens"] == 1000 + out["output_tokens"]
    assert out["context"] == {"tokens": 1000, "window": SMALL_WINDOW, "estimated": False, "model": None}


async def test_the_learned_size_belongs_to_the_model_that_refused(monkeypatch):
    r = make_runner(monkeypatch, window=None)
    complete, refused = r.llm.complete, []

    async def refuse_once(messages, tools=None, tool_choice="auto"):
        if not refused:
            refused.append(True)
            exc = RuntimeError("This model's maximum context length is 16000 tokens.")
            exc.refused_by = ("p", "fallback")
            raise exc
        return await complete(messages, tools)

    monkeypatch.setattr(r.llm, "complete", refuse_once)
    await r._complete_in_context(_history(40), [])
    assert r._windows == {("p", "fallback"): 16000} and r.records[0][0].model == "fallback"


async def test_the_answer_to_a_request_goes_out_as_a_compaction_event(monkeypatch):
    r = make_runner(monkeypatch)
    r.asked = {"focus": ""}
    await r._complete_in_context(_history(1, size=10), [])
    source, kind, text = r.events[0]
    assert (source, kind) == ("orchestrator", "compaction")
    assert json.loads(text) == {"state": "skipped", "agent": "orchestrator",
                                "text": "nothing to compact yet: the conversation is still short"}


async def test_a_model_of_unknown_size_is_compacted_before_the_call(monkeypatch):
    r = make_runner(monkeypatch, window=None)
    _, kept = await r._complete_in_context(_history(90, size=5000), [])
    done, trigger, _, _ = r.records[0]
    assert trigger == "auto" and done.after < done.before
    assert r.llm.seen[0] == kept and _pairs_hold(kept)
    assert r._policy(("", "")).window is None


async def test_a_refusal_that_names_no_size_still_shortens_well_below_what_was_refused(monkeypatch):
    r = make_runner(monkeypatch, window=None)
    complete, refused = r.llm.complete, []

    async def refuse_once(messages, tools=None, tool_choice="auto"):
        if not refused:
            refused.append(True)
            raise RuntimeError("context_length_exceeded")
        return await complete(messages, tools)

    monkeypatch.setattr(r.llm, "complete", refuse_once)
    history = [*_history(4, size=200), *_turn(9, size=60_000)]
    await r._complete_in_context(history, [])
    done, trigger, _, _ = r.records[0]
    assert trigger == "overflow" and done.after < done.before * 0.6
