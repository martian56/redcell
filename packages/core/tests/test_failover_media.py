"""A fallback model gets attachments in a form it can read."""

import types

import pytest
from redcell_core import helper_models as hm
from redcell_core.config import settings
from redcell_core.engine import llm as llm_mod
from redcell_core.engine import media
from redcell_core.engine.llm import LlmClient
from redcell_core.engine.runner import LiveRunner
from redcell_core.schemas import LlmSettings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
VISION, TEXT_ONLY = ("anthropic", "claude-opus-5-5"), ("deepseek", "deepseek-v4-pro")
SHOT = {"kind": "image", "fileId": "f1", "mime": "image/png", "name": "login.png"}
PROVIDERS = [hm.ProviderInfo("anthropic", "Anthropic", ("claude-opus-5-5", "claude-haiku-5-5")),
             hm.ProviderInfo("deepseek", "DeepSeek", ("deepseek-v4-pro",)),
             hm.ProviderInfo("google", "Google", ("gemini-3.6-flash",))]


def _client(model, sent, down):
    client = LlmClient(LlmSettings(provider=model[0], model=model[1]))

    async def once(messages, tools=None, tool_choice="auto"):
        sent.append((model, messages))
        if model in down:
            raise RuntimeError("down")
        return {"role": "assistant", "content": "ok", "answered_by": {"provider": model[0], "model": model[1]}}

    client._complete_once = once
    return client


@pytest.fixture
def run(monkeypatch):
    state = types.SimpleNamespace(sent=[], down={VISION}, helpers=[], events=[], chat=[], booked=[], choices={},
                                  keyed={"anthropic", "deepseek", "google"})
    monkeypatch.setattr(settings, "run_mode", "live")
    primary = _client(VISION, state.sent, state.down)
    primary.fallbacks = [_client(TEXT_ONLY, state.sent, state.down)]
    r = LiveRunner(object(), "run-failover")
    r.llm = primary

    async def load(fid):
        return types.SimpleNamespace(id=fid), PNG

    async def describe(resolution, data, mime):
        state.helpers.append((resolution.provider, resolution.model))
        return media.HelperOut("a login form", resolution.label, 0.002, 300)

    async def context(s):
        return PROVIDERS, state.keyed, state.choices, VISION

    async def event(source, typ, text):
        state.events.append(text)

    async def say(text):
        state.chat.append(text)
        return {"sent": True}

    async def book(out, source):
        state.booked.append(source)

    monkeypatch.setattr(media, "_load", load)
    monkeypatch.setattr(media, "describe_image", describe)
    monkeypatch.setattr(hm, "context", context)
    monkeypatch.setattr(r, "_event", event)
    monkeypatch.setattr(r, "_message_operator", say)
    monkeypatch.setattr(r, "_book_usage", book)
    state.runner, state.primary = r, primary
    return state


def _messages(**extra):
    return [{"role": "user", "content": "look", media.MEDIA_KEY: [{**SHOT, **extra}]}]


async def test_a_text_only_fallback_gets_a_helper_reading_of_the_image(run):
    await run.runner._complete(_messages(), [])
    (first, native), (second, read) = run.sent
    assert first == VISION and native[0]["content"][1]["type"] == "image_url"
    assert second == TEXT_ONLY and isinstance(read[0]["content"], str) and "a login form" in read[0]["content"]
    assert run.booked.count("helper") == 1


async def test_the_image_is_read_once_for_all_later_calls(run):
    for _ in range(3):
        await run.runner._complete(_messages(), [])
    assert len(run.helpers) == 1 and [m for m, _ in run.sent] == [VISION, TEXT_ONLY, TEXT_ONLY, TEXT_ONLY]
    assert all("a login form" in msgs[0]["content"] for model, msgs in run.sent if model == TEXT_ONLY)


@pytest.mark.parametrize("choice", [None, {"main": True}, {"provider": VISION[0], "model": VISION[1]}])
async def test_the_failed_primary_is_not_the_helper(run, choice):
    run.choices = {"see_image": choice}
    await run.runner._complete(_messages(), [])
    assert run.helpers == [("google", "gemini-3.6-flash")]


async def test_another_model_of_the_primary_provider_helps_when_nothing_else_can(run):
    run.keyed = {"anthropic", "deepseek"}
    await run.runner._complete(_messages(), [])
    assert run.helpers == [("anthropic", "claude-haiku-5-5")]


async def test_an_image_forced_on_the_primary_is_not_forced_on_the_fallback(run):
    await run.runner._complete(_messages(forced=True), [])
    assert isinstance(run.sent[1][1][0]["content"], str)


async def test_the_run_goes_on_when_nothing_can_read_the_image(run):
    run.keyed = {"deepseek"}
    for _ in range(2):
        out = await run.runner._complete(_messages(), [])
    assert out["content"] == "ok" and "no other model could read it" in run.sent[-1][1][0]["content"]
    assert len(run.chat) == 1 and "login.png" in run.chat[0]


async def test_a_return_to_the_primary_and_a_second_failover_are_logged(run, monkeypatch):
    plain = [{"role": "user", "content": "hi"}]
    clock = [0.0]
    monkeypatch.setattr(llm_mod.time, "monotonic", lambda: clock[0])
    await run.runner._complete(plain, [])
    clock[0] += llm_mod.FAILOVER_COOLDOWN_SECONDS + 1
    await run.runner._complete(plain, [])
    assert len(run.events) == 1
    run.down.clear()
    clock[0] += llm_mod.FAILOVER_COOLDOWN_SECONDS + 1
    await run.runner._complete(plain, [])
    run.down.add(VISION)
    await run.runner._complete(plain, [])
    assert [e.split(":")[0] for e in run.events] == ["model failover", "model failover over", "model failover"]
