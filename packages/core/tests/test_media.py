"""Operator attachments reach the main model natively or through a helper, and say so when neither can."""

import io
import sys
import types
import zipfile

import pytest
from redcell_core import helper_models as hm
from redcell_core.engine import media

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 64


class FakeClient:
    calls: list = []

    def __init__(self, cfg):
        self.cfg = cfg

    async def complete(self, messages, tools=None, tool_choice="auto"):
        FakeClient.calls.append((self.cfg.provider, self.cfg.model, messages))
        return {"content": f"reading by {self.cfg.model}", "cost": 0.0021, "usage_tokens": 321}

    def _kwargs(self):
        return {"api_key": "k", "timeout": 5}

    def _model(self):
        return self.cfg.model


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeClient.calls = []
    files = {}

    async def fake_load(fid):
        if fid not in files:
            return None
        return types.SimpleNamespace(id=fid), files[fid]

    async def fake_settings(provider, model):
        return media.LlmSettings(provider=provider, model=model, api_key="k")

    monkeypatch.setattr(media, "_load", fake_load)
    monkeypatch.setattr(media, "LlmClient", FakeClient)
    monkeypatch.setattr(media, "llm_settings", fake_settings)
    return files


def att(fid, name, ct, **extra):
    return {"fileId": fid, "filename": name, "contentType": ct, "size": 10, **extra}


def resolver_for(**by_task):
    async def resolve(task):
        found = by_task.get(task)
        if found is None:
            return hm.Resolution(task, source="none", reason="No model you have a key for can do it.")
        provider, model, kind = found
        return hm.Resolution(task, provider, model, kind=kind, source="automatic")
    return resolve


async def test_image_goes_natively_to_a_vision_main_model(fakes):
    fakes["f1"] = PNG
    out = await media.prepare([att("f1", "login.png", "image/png")], main=("anthropic", "claude-opus-5-5"),
                              resolver=resolver_for())
    assert out.media == [{"kind": "image", "fileId": "f1", "mime": "image/png", "name": "login.png"}]
    assert not FakeClient.calls and out.cost == 0
    msg = media.message("[Operator message] look", out)
    assert media.MEDIA_KEY in msg and "login.png" in msg["content"]


async def test_image_goes_through_the_see_image_helper_for_a_text_model(fakes):
    fakes["f1"] = PNG
    out = await media.prepare([att("f1", "login.png", "image/png")], main=("deepseek", "deepseek-v4-pro"),
                              resolver=resolver_for(see_image=("google", "gemini-3.6-flash", "chat")),
                              wrap=lambda t: f"<<{t}>>")
    assert not out.media
    provider, model, messages = FakeClient.calls[0]
    assert (provider, model) == ("google", "gemini-3.6-flash")
    parts = messages[0]["content"]
    assert parts[1]["type"] == "image_url" and parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "The operator attached the image login.png" in out.lines[0]
    assert "gemini-3.6-flash looked at it for you" in out.lines[0]
    assert "answer as if you had seen it yourself" in out.lines[0]
    assert "<<reading by gemini-3.6-flash>>" in out.lines[0]
    assert out.updates[0] == {"derivedText": "reading by gemini-3.6-flash", "derivedBy": "google/gemini-3.6-flash"}
    assert out.cost == pytest.approx(0.0021) and out.tokens == 321


async def test_missing_helper_tells_the_operator_which_one(fakes):
    fakes["f1"] = PNG
    out = await media.prepare([att("f1", "login.png", "image/png")], main=("deepseek", "deepseek-v4-pro"),
                              resolver=resolver_for())
    assert out.notices and "I could not read login.png" in out.notices[0]
    assert "no available model can read it" in out.lines[0]
    assert out.updates[0]["unreadable"]


async def test_unreadable_attachment_is_not_reported_twice(fakes):
    out = await media.prepare([att("f1", "a.png", "image/png", unreadable="no model")],
                              main=("deepseek", "deepseek-v4-pro"), resolver=resolver_for())
    assert not out.notices and "no available model" in out.lines[0]


async def test_pdf_native_or_read_file_helper(fakes):
    fakes["p"] = PDF
    native = await media.prepare([att("p", "scope.pdf", "application/pdf")], main=("openai", "gpt-5.5"),
                                 resolver=resolver_for())
    assert native.media[0]["kind"] == "file"
    helped = await media.prepare([att("p", "scope.pdf", "application/pdf")], main=("deepseek", "deepseek-v4-pro"),
                                 resolver=resolver_for(read_file=("anthropic", "claude-haiku-5-5", "chat")))
    part = FakeClient.calls[-1][2][0]["content"][1]
    assert part["type"] == "file" and part["file"]["file_data"].startswith("data:application/pdf;base64,")
    assert "the document scope.pdf" in helped.lines[0] and "the document's text" in helped.lines[0]


async def test_audio_uses_a_transcription_model(fakes, monkeypatch):
    fakes["a"] = WAV
    seen = {}

    async def atranscription(model, file, **kwargs):
        seen["model"], seen["file"] = model, file
        return types.SimpleNamespace(text="scan the admin panel", duration=30)

    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace(atranscription=atranscription))
    out = await media.prepare([att("a", "note.wav", "audio/wav")], main=("deepseek", "deepseek-v4-pro"),
                              resolver=resolver_for(hear_audio=("openai", "whisper-1", "transcription")))
    assert seen["model"] == "whisper-1" and seen["file"][0] == "note.wav"
    assert "scan the admin panel" in out.lines[0]
    assert out.cost == pytest.approx(0.003)


async def test_audio_through_a_chat_model_sends_input_audio(fakes):
    fakes["a"] = WAV
    out = await media.prepare([att("a", "note.wav", "audio/wav")], main=("deepseek", "deepseek-v4-pro"),
                              resolver=resolver_for(hear_audio=("google", "gemini-3.6-flash", "chat")))
    part = FakeClient.calls[-1][2][0]["content"][1]
    assert part["type"] == "input_audio" and part["input_audio"]["format"] == "wav"
    assert out.updates[0]["derivedBy"] == "google/gemini-3.6-flash"


async def test_voice_message_with_transcript_calls_nothing(fakes):
    out = await media.prepare([att("a", "voice.webm", "audio/webm", voice=True, transcript="hi",
                                   transcribedBy="openai/whisper-1")],
                              main=("deepseek", "deepseek-v4-pro"), resolver=resolver_for())
    assert not FakeClient.calls and "voice message" in out.lines[0]


async def test_text_and_docx_are_read_locally(fakes):
    fakes["t"] = b"admin:hunter2\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", "<w:document><w:p><w:t>Rules of engagement</w:t></w:p></w:document>")
    fakes["d"] = buf.getvalue()
    out = await media.prepare([att("t", "creds.txt", "text/plain"), att("d", "roe.docx", "application/octet-stream")],
                              main=("deepseek", "deepseek-v4-pro"), resolver=resolver_for(), staged={"creds.txt"})
    assert "admin:hunter2" in out.lines[0] and "/root/assessment/creds.txt" in out.lines[0]
    assert "Rules of engagement" in out.lines[1]
    assert not FakeClient.calls


async def test_offline_names_files_only(fakes):
    out = await media.prepare([att("x", "a.png", "image/png")], main=("anthropic", "claude-opus-5-5"), offline=True)
    assert out.lines == ["[Operator attached a.png.]"] and not out.media


async def test_hydrate_sends_only_the_newest_media_and_keeps_transcripts_clean():
    msgs = [{"role": "user", "content": f"m{i}", media.MEDIA_KEY: [
        {"kind": "image", "fileId": f"f{i}", "mime": "image/png", "name": f"s{i}.png"}]} for i in range(5)]

    async def loader(fid):
        return PNG

    out = await media.hydrate(msgs, main=("anthropic", "claude-opus-5-5"), loader=loader, keep=3)
    assert all(media.MEDIA_KEY not in m for m in out)
    assert all(media.MEDIA_KEY in m for m in msgs)
    assert isinstance(out[0]["content"], str) and "shared earlier" in out[0]["content"]
    assert isinstance(out[4]["content"], list) and out[4]["content"][1]["type"] == "image_url"
    assert sum(isinstance(m["content"], list) for m in out) == 3


async def test_hydrate_drops_media_a_text_model_cannot_take():
    msgs = [{"role": "user", "content": "look", media.MEDIA_KEY: [
        {"kind": "image", "fileId": "f", "mime": "image/png", "name": "s.png"}]}]

    async def loader(fid):
        return PNG

    out = await media.hydrate(msgs, main=("deepseek", "deepseek-v4-pro"), loader=loader)
    assert out[0]["content"].endswith("[s.png cannot be passed to this model.]")


async def test_hydrate_is_a_no_op_without_media():
    msgs = [{"role": "user", "content": "x"}]
    assert await media.hydrate(msgs, main=("a", "b")) is msgs


async def test_forced_main_model_gets_the_image_natively(fakes):
    fakes["f1"] = PNG

    async def forced(task):
        return hm.Resolution(task, "custom", "my-model", native=True, source="explicit")

    out = await media.prepare([att("f1", "login.png", "image/png")], main=("custom", "my-model"), resolver=forced)
    assert out.media == [{"kind": "image", "fileId": "f1", "mime": "image/png", "name": "login.png", "forced": True}]
    assert not FakeClient.calls

    async def loader(fid):
        return PNG

    sent = await media.hydrate([media.message("look", out)], main=("custom", "my-model"), loader=loader)
    assert sent[0]["content"][1]["type"] == "image_url"


@pytest.mark.parametrize(
    ("task", "filename", "content_type", "payload", "main"),
    [
        ("see_image", "login.png", "image/png", PNG, ("anthropic", "claude-opus-5-5")),
        ("read_file", "scope.pdf", "application/pdf", PDF, ("openai", "gpt-5.5")),
        ("watch_video", "clip.mp4", "video/mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32, ("google", "gemini-3.6-pro")),
    ],
)
async def test_explicit_helper_overrides_multimodal_main_model(fakes, task, filename, content_type, payload, main):
    fakes["f1"] = payload
    calls = []

    async def explicit(requested_task):
        calls.append(requested_task)
        return hm.Resolution(
            requested_task,
            "google",
            "gemini-3.6-flash",
            kind="chat",
            native=False,
            source="explicit",
        )

    out = await media.prepare([att("f1", filename, content_type)], main=main, resolver=explicit)
    assert calls == [task]
    assert not out.media
    assert FakeClient.calls[0][:2] == ("google", "gemini-3.6-flash")
    assert out.updates[0] == {
        "derivedText": "reading by gemini-3.6-flash",
        "derivedBy": "google/gemini-3.6-flash",
    }


async def test_default_resolver_reuses_lookup_and_handles_missing_key_or_config(fakes, monkeypatch):
    from contextlib import asynccontextmanager

    from redcell_core.repositories import provider_credentials as creds_repo
    from redcell_core.repositories import providers as providers_repo
    from redcell_core.repositories import settings as settings_repo

    fakes["f1"] = PNG
    fakes["f2"] = PNG
    fakes["f3"] = PNG
    state = {
        "sessions": 0,
        "keyed": ["anthropic", "google"],
        "llm": {
            "provider": "anthropic",
            "model": "claude-opus-5-5",
            "helpers": {"see_image": {"provider": "google", "model": "gemini-3.6-flash"}},
        },
    }

    @asynccontextmanager
    async def fake_scope():
        state["sessions"] += 1
        yield object()

    async def fake_providers(_s):
        return [
            types.SimpleNamespace(id="anthropic", label="Anthropic", models=["claude-opus-5-5"], needs_key=True),
            types.SimpleNamespace(id="google", label="Google Gemini", models=["gemini-3.6-flash"], needs_key=True),
        ]

    async def fake_keyed(_s):
        return list(state["keyed"])

    async def fake_settings(_s):
        return types.SimpleNamespace(llm=state["llm"])

    monkeypatch.setattr(media, "session_scope", fake_scope)
    monkeypatch.setattr(providers_repo, "list_all", fake_providers)
    monkeypatch.setattr(creds_repo, "keyed_ids", fake_keyed)
    monkeypatch.setattr(settings_repo, "get", fake_settings)

    atts = [att("f1", "a.png", "image/png"), att("f2", "b.png", "image/png"), att("f3", "c.png", "image/png")]
    out = await media.prepare(atts, main=("anthropic", "claude-opus-5-5"))
    assert state["sessions"] == 1
    assert not out.media
    assert len(FakeClient.calls) == 3
    assert all(call[:2] == ("google", "gemini-3.6-flash") for call in FakeClient.calls)

    FakeClient.calls = []
    state["sessions"] = 0
    state["keyed"] = ["anthropic"]
    no_key = await media.prepare([att("f1", "a.png", "image/png")], main=("anthropic", "claude-opus-5-5"))
    assert state["sessions"] == 1
    assert len(no_key.media) == 1 and no_key.media[0]["kind"] == "image"
    assert not FakeClient.calls

    state["sessions"] = 0
    state["llm"] = None
    no_cfg = await media.prepare([att("f1", "a.png", "image/png")], main=("anthropic", "claude-opus-5-5"))
    assert state["sessions"] == 1
    assert len(no_cfg.media) == 1 and no_cfg.media[0]["kind"] == "image"
    assert not FakeClient.calls


async def test_resolver_failure_preserves_native_media_with_sanitized_notice(fakes, monkeypatch):
    import logging
    from contextlib import asynccontextmanager

    from redcell_core.logs import JsonFormatter

    fakes["f1"] = PNG
    fakes["f2"] = PNG
    secret_marker = "db://internal-dsn-secret"
    attempts = 0
    logged: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            logged.append(JsonFormatter().format(record))

    handler = _Capture(level=logging.WARNING)
    media._log.addHandler(handler)
    try:
        @asynccontextmanager
        async def broken_scope():
            nonlocal attempts
            attempts += 1
            raise RuntimeError(f"{secret_marker} connection refused")
            yield object()

        monkeypatch.setattr(media, "session_scope", broken_scope)
        out = await media.prepare(
            [att("f1", "a.png", "image/png"), att("f2", "b.png", "image/png")],
            main=("anthropic", "claude-opus-5-5"),
        )
    finally:
        media._log.removeHandler(handler)

    assert attempts == 1
    assert [m["fileId"] for m in out.media] == ["f1", "f2"]
    assert not FakeClient.calls
    assert len(out.notices) == 2
    assert all("Could not check helper settings" in n and "prepared it as native media" in n for n in out.notices)
    assert all(secret_marker not in text for text in (*out.notices, *out.lines, *logged))
    assert len(logged) == 1 and "RuntimeError" in logged[0]


async def test_resolver_failure_for_text_only_main_uses_sanitized_notice(fakes):
    import logging

    from redcell_core.logs import JsonFormatter

    fakes["f1"] = PNG
    secret_marker = "db://internal-dsn-secret"
    logged: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            logged.append(JsonFormatter().format(record))

    async def broken(_task):
        raise RuntimeError(f"{secret_marker} connection refused")

    handler = _Capture(level=logging.WARNING)
    media._log.addHandler(handler)
    try:
        out = await media.prepare(
            [att("f1", "a.png", "image/png")],
            main=("deepseek", "deepseek-v4-pro"),
            resolver=broken,
        )
    finally:
        media._log.removeHandler(handler)

    assert not out.media
    assert not FakeClient.calls
    assert out.updates == {}
    assert out.notices == ["I could not read a.png: helper settings could not be loaded."]
    assert all(secret_marker not in text for text in (*out.notices, *out.lines, *logged))
    assert len(logged) == 1 and "RuntimeError" in logged[0]


class _Resp:
    def __init__(self, status=200, payload=None, content=b"", ctype="audio/mpeg"):
        self.status_code = status
        self._payload = payload
        self.content = content
        self.headers = {"content-type": ctype}
        self.text = str(payload)

    def json(self):
        return self._payload


class _Http:
    calls: list = []
    reply: _Resp = _Resp()

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, headers=None):
        _Http.calls.append((url, json, headers))
        return _Http.reply


@pytest.fixture
def http(monkeypatch):
    import httpx
    _Http.calls = []
    monkeypatch.setattr(httpx, "AsyncClient", _Http)

    async def fake_settings(provider, model):
        return media.LlmSettings(provider=provider, model=model, api_key="sk-or-test")

    monkeypatch.setattr(media, "llm_settings", fake_settings)
    return _Http


async def test_openrouter_transcription_posts_base64_and_books_the_reported_cost(http):
    http.reply = _Resp(payload={"text": "scan the admin panel", "usage": {"seconds": 4, "cost": 0.0004}})
    r = hm.Resolution("hear_audio", "openrouter", "openai/whisper-1", kind="transcription", source="automatic")
    out = await media.transcribe(r, WAV, "audio/wav", "v.wav")
    url, body, headers = http.calls[0]
    assert url == "https://openrouter.ai/api/v1/audio/transcriptions"
    assert body["model"] == "openai/whisper-1" and body["input_audio"]["format"] == "wav"
    assert headers == {"Authorization": "Bearer sk-or-test"}
    assert out.text == "scan the admin panel" and out.cost == 0.0004


async def test_openrouter_transcription_error_is_reported(http):
    http.reply = _Resp(status=400, payload={"error": {"message": "unsupported format"}})
    r = hm.Resolution("hear_audio", "openrouter", "openai/whisper-1", kind="transcription", source="automatic")
    with pytest.raises(media.HelperError, match="unsupported format"):
        await media.transcribe(r, WAV, "audio/webm", "v.webm")
    assert http.calls[0][1]["input_audio"]["format"] == "webm"


async def test_openrouter_speech_uses_the_model_voice_and_format(http):
    http.reply = _Resp(content=b"ID3" + b"\x00" * 40)
    r = hm.Resolution("speak", "openrouter", "hexgrad/kokoro-82m", kind="speech", source="automatic")
    audio, mime, cost = await media.speak(r, "a" * 1000)
    url, body, _ = http.calls[0]
    assert url == "https://openrouter.ai/api/v1/audio/speech"
    assert body["voice"] == "af_alloy" and body["response_format"] == "mp3"
    assert mime == "audio/mpeg" and cost == pytest.approx(0.00099)


async def test_openrouter_speech_without_mp3_is_wrapped_as_wav(http):
    http.reply = _Resp(content=b"\x00\x01" * 100, ctype="audio/pcm")
    r = hm.Resolution("speak", "openrouter", "heygen/heygen-voice-1-turbo", kind="speech", source="automatic")
    audio, mime, _ = await media.speak(r, "hello")
    assert http.calls[0][1]["response_format"] == "pcm"
    assert audio.startswith(b"RIFF") and mime == "audio/wav"


async def test_speech_without_a_published_voice_sends_none(http):
    http.reply = _Resp(content=b"ID3" + b"\x00" * 40)
    r = hm.Resolution("speak", "openrouter", "qwen/qwen-audio-3.1-tts-next", kind="speech", source="automatic")
    await media.speak(r, "hello")
    assert "voice" not in http.calls[0][1]


async def test_direct_speech_uses_the_model_voice_not_alloy(monkeypatch):
    seen = {}

    async def aspeech(model, input, **kwargs):
        seen.update(kwargs, model=model)
        return types.SimpleNamespace(content=b"ID3" + b"\x00" * 40)

    async def fake_settings(provider, model):
        return media.LlmSettings(provider=provider, model=model, api_key="k")

    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace(aspeech=aspeech))
    monkeypatch.setattr(media, "llm_settings", fake_settings)
    from redcell_core import model_caps
    from redcell_core.engine.llm import LlmClient

    monkeypatch.setattr(media, "LlmClient", LlmClient)
    monkeypatch.setattr(model_caps, "_litellm_names", lambda: None)
    r = hm.Resolution("speak", "groq", "canopylabs/orpheus-v1-english", kind="speech", source="automatic")
    await media.speak(r, "hello")
    assert seen["voice"] == "troy" and seen["model"] == "groq/canopylabs/orpheus-v1-english"
    await media.speak(hm.Resolution("speak", "openai", "acme-voice-9", source="explicit"), "hello")
    assert seen["voice"] == "alloy" and seen["model"] == "acme-voice-9"


@pytest.mark.parametrize("task", ["speak", "hear_audio"])
async def test_a_custom_endpoint_without_an_address_is_never_called(monkeypatch, task):
    called = []

    async def call(**kwargs):
        called.append(kwargs)
        return types.SimpleNamespace(content=b"ID3" + b"\x00" * 40, text="hi")

    async def fake_settings(provider, model):
        return media.LlmSettings(provider=provider, model=model, api_key="", api_base=base)

    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace(aspeech=call, atranscription=call))
    monkeypatch.setattr(media, "llm_settings", fake_settings)
    from redcell_core.engine.llm import LlmClient

    monkeypatch.setattr(media, "LlmClient", LlmClient)
    r = hm.Resolution(task, "custom", "acme-whisper", kind="transcription", source="explicit")

    async def run():
        if task == "speak":
            return await media.speak(r, "hello")
        return await media.transcribe(r, WAV, "audio/wav", "a.wav")

    base = None
    with pytest.raises(media.HelperError, match="custom"):
        await run()
    assert not called
    base = "http://localhost:9000/v1"
    await run()
    assert called[0]["api_base"] == base
    assert task != "speak" or called[0]["voice"] == "alloy"


@pytest.mark.parametrize(
    ("duration_ms", "size", "mime", "resp", "expected"),
    [
        (5000, 1, "audio/wav", types.SimpleNamespace(duration=90), 1.5),
        (None, 1, "audio/wav", {"duration": 30}, 0.5),
        (90000, 1, "audio/wav", None, 1.5),
        (None, 1920000, "audio/wav", None, 1.0),
        (None, 1920000, "audio/webm", None, 2.0),
        (None, 10, "audio/webm", None, pytest.approx(1 / 60)),
        (None, 1920000, "audio/webm", {"duration": 0}, 2.0),
    ],
)
def test_minutes_prefers_reply_then_ms_then_size(duration_ms, size, mime, resp, expected):
    assert media._minutes(duration_ms, size, mime, resp) == expected


@pytest.mark.parametrize(
    ("caps", "expected"),
    [
        (None, "mp3"),
        (types.SimpleNamespace(formats=["wav", "pcm"]), "wav"),
        (types.SimpleNamespace(formats=["pcm", "opus"]), "pcm"),
        (types.SimpleNamespace(formats=["opus", "aac"]), "opus"),
    ],
)
def test_pick_format_prefers_mp3_then_wav_then_pcm_then_first(caps, expected):
    assert media.pick_format(caps) == expected


@pytest.mark.parametrize(
    ("caps", "expected"),
    [
        (types.SimpleNamespace(price={"per_million_chars": 15}), 0.045),
        (types.SimpleNamespace(price={"per_second": 0.0002}), 0.04),
        (types.SimpleNamespace(price={"per_million_tokens": [0.6, 12]}), 0.06045),
        (None, 0.0),
        (types.SimpleNamespace(price={"per_million_tokens": [1]}), 0.0),
    ],
)
def test_speech_cost_by_pricing_model(caps, expected):
    assert media.speech_cost(caps, "a" * 3000) == expected
