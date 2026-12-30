"""The helper resolver: explicit choice, then the main model natively, then the best keyed model."""

from redcell_core import helper_models as hm
from redcell_core import model_caps

PROVIDERS = [
    hm.ProviderInfo("anthropic", "Anthropic", ("claude-opus-5-5", "claude-haiku-5-5")),
    hm.ProviderInfo("openai", "OpenAI", ("gpt-5.5", "gpt-5.4-mini")),
    hm.ProviderInfo("google", "Google Gemini", ("gemini-3.6-flash", "gemini-3.1-flash-lite")),
    hm.ProviderInfo("deepseek", "DeepSeek", ("deepseek-v4-pro",)),
    hm.ProviderInfo("groq", "Groq (fast)", ("openai/gpt-oss-20b",)),
    hm.ProviderInfo("ollama", "Ollama (local)", ("gemma-4-31b-it",), needs_key=False),
]


def resolve(task, main, keyed, choice=None):
    return hm.resolve_helper(task, main=main, providers=PROVIDERS, keyed=set(keyed), choice=choice)


def test_explicit_choice_wins_when_its_provider_has_a_key():
    r = resolve("see_image", ("deepseek", "deepseek-v4-pro"), {"deepseek", "openai", "google"},
                {"provider": "openai", "model": "gpt-5.5"})
    assert (r.provider, r.model, r.source, r.native) == ("openai", "gpt-5.5", "explicit", False)


def test_explicit_choice_without_a_key_falls_back_and_says_so():
    r = resolve("see_image", ("deepseek", "deepseek-v4-pro"), {"deepseek", "google"},
                {"provider": "openai", "model": "gpt-5.5"})
    assert r.source == "automatic" and r.provider == "google"
    assert "has no API key" in r.reason


def test_native_main_model_needs_no_helper():
    r = resolve("see_image", ("anthropic", "claude-opus-5-5"), {"anthropic", "google"})
    assert r.native and r.source == "native" and r.model == "claude-opus-5-5"
    r = resolve("read_file", ("anthropic", "claude-opus-5-5"), {"anthropic"})
    assert r.native


def test_same_provider_as_the_main_model_comes_first():
    r = resolve("hear_audio", ("openai", "gpt-5.5"), {"openai", "google", "groq"})
    assert r.provider == "openai" and r.kind == "transcription"


def test_cheapest_capable_model_otherwise():
    r = resolve("hear_audio", ("deepseek", "deepseek-v4-pro"), {"deepseek", "openai", "groq"})
    assert (r.provider, r.model) == ("groq", "whisper-large-v3-turbo")


def test_resolution_is_deterministic():
    a = resolve("see_image", ("deepseek", "deepseek-v4-pro"), {"deepseek", "openai", "google", "anthropic"})
    b = resolve("see_image", ("deepseek", "deepseek-v4-pro"), {"anthropic", "google", "openai", "deepseek"})
    assert (a.provider, a.model) == (b.provider, b.model)


def test_nothing_available_names_providers_that_would_help():
    r = resolve("hear_audio", ("deepseek", "deepseek-v4-pro"), {"deepseek"})
    assert not r.available and r.source == "none"
    assert "transcribe audio" in r.reason
    assert "OpenAI" in r.enable_with and "DeepSeek" not in r.enable_with
    assert "Ollama (local)" not in r.enable_with


def test_keyless_local_providers_are_not_picked_automatically():
    r = resolve("see_image", ("deepseek", "deepseek-v4-pro"), {"deepseek"})
    assert not r.available


def test_speak_and_draw_use_specialists():
    speak = resolve("speak", ("deepseek", "deepseek-v4-pro"), {"deepseek", "openai"})
    assert speak.provider == "openai" and speak.kind == "speech"
    draw = resolve("draw", ("deepseek", "deepseek-v4-pro"), {"deepseek", "openai"})
    assert draw.model == "gpt-image-1" and draw.kind == "image"


def test_video_needs_a_video_model():
    r = resolve("watch_video", ("openai", "gpt-5.5"), {"openai"})
    assert not r.available
    r = resolve("watch_video", ("openai", "gpt-5.5"), {"openai", "google"})
    assert r.provider == "google"


def test_specialists_never_join_the_chat_candidates_of_other_tasks():
    options = hm.candidates("see_image", PROVIDERS)
    assert all(o.kind == "chat" for o in options)
    assert any(o.model == "whisper-1" for o in hm.candidates("hear_audio", PROVIDERS))


OPENROUTER = [hm.ProviderInfo("openrouter", "OpenRouter", ("deepseek/deepseek-v4-pro", "google/gemini-3.1-flash-lite",
                                                          "meta/muse-ember", "openrouter/auto"))]


def test_cheaper_capable_model_wins_on_synced_prices(monkeypatch):
    from redcell_core.engine import pricing
    from redcell_core.engine.pricing import exact_price

    monkeypatch.setitem(
        pricing.SYNCED,
        "openrouter",
        {
            **pricing.SYNCED.get("openrouter", {}),
            "meta/muse-ember": (0.1, 0.5),
            "google/gemini-3.1-flash-lite": (0.25, 1.5),
        },
    )
    assert exact_price("meta/muse-ember", "openrouter") == (0.1, 0.5)
    assert exact_price("google/gemini-3.1-flash-lite", "openrouter") == (0.25, 1.5)
    r = hm.resolve_helper("see_image", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=OPENROUTER,
                          keyed={"openrouter"})
    assert (r.provider, r.model) == ("openrouter", "meta/muse-ember")


def test_a_model_without_a_price_ranks_after_priced_ones():
    unpriced = model_caps.ModelCaps(provider="openrouter", model="acme/new-vision", input=("text", "image"))
    priced = hm.candidates("see_image", OPENROUTER)
    ranked = hm.rank("see_image", [unpriced, *priced], "openrouter")
    assert ranked[-1].model == "acme/new-vision" and ranked[0].model == "meta/muse-ember"


def test_routers_are_never_picked_automatically():
    assert all(not c.model.startswith("openrouter/") for c in hm.candidates("see_image", OPENROUTER))


def test_muse_ember_reads_everything_itself():
    r = hm.resolve_helper("hear_audio", main=("openrouter", "meta/muse-ember"), providers=OPENROUTER,
                          keyed={"openrouter"})
    assert r.native and r.source == "native"


def test_a_main_model_with_unknown_capabilities_is_reported_as_unknown():
    r = hm.resolve_helper("see_image", main=("custom", "my-model"), providers=PROVIDERS, keyed={"openai"})
    assert r.main_unknown and r.source == "automatic"
    assert "does not know what my-model can read" in r.reason and "Main model" in r.reason
    known = hm.resolve_helper("see_image", main=("deepseek", "deepseek-v4-pro"), providers=PROVIDERS,
                              keyed={"openai"})
    assert not known.main_unknown


def test_forcing_main_model_sends_it_natively():
    r = hm.resolve_helper("see_image", main=("custom", "my-model"), providers=PROVIDERS, keyed={"openai"},
                          choice={"main": True})
    assert r.native and r.source == "explicit" and (r.provider, r.model) == ("custom", "my-model")


def test_the_default_model_is_preferred_over_the_cheapest():
    r = hm.resolve_helper("see_image", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=OPENROUTER,
                          keyed={"openrouter"}, default=("openrouter", "google/gemini-3.1-flash-lite"))
    assert r.model == "google/gemini-3.1-flash-lite" and r.reason.endswith("your default model.")


def test_the_default_model_is_skipped_when_it_cannot_help():
    r = hm.resolve_helper("see_image", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=OPENROUTER,
                          keyed={"openrouter"}, default=("deepseek", "deepseek-v4-pro"))
    assert r.model == "meta/muse-ember"
    assert r.reason.endswith("the cheapest capable model on OpenRouter.")
    no_key = hm.resolve_helper("see_image", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=OPENROUTER,
                               keyed={"openrouter"}, default=("anthropic", "claude-opus-5-5"))
    assert no_key.model == "meta/muse-ember"


def test_the_run_model_is_not_its_own_helper():
    r = hm.resolve_helper("see_image", main=("deepseek", "deepseek-v4-pro"), providers=PROVIDERS,
                          keyed={"deepseek", "openai"}, default=("deepseek", "deepseek-v4-pro"))
    assert r.provider == "openai"


def _openrouter_everything():
    import json
    ids = tuple(json.loads((model_caps.CAPABILITIES_FILE.parent / "openrouter_models.json").read_text(encoding="utf-8")))
    return [hm.ProviderInfo("openrouter", "OpenRouter", ids)]


def test_an_openrouter_key_alone_can_read_aloud_and_transcribe():
    providers = _openrouter_everything()
    speak = hm.resolve_helper("speak", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=providers,
                              keyed={"openrouter"})
    assert speak.available and speak.kind == "speech" and speak.provider == "openrouter"
    hear = hm.resolve_helper("hear_audio", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=providers,
                             keyed={"openrouter"})
    assert hear.available and hear.kind == "transcription"
    draw = hm.resolve_helper("draw", main=("openrouter", "deepseek/deepseek-v4-pro"), providers=providers,
                             keyed={"openrouter"})
    assert draw.available and draw.kind == "image"


def test_the_cheapest_priced_speech_model_wins_and_free_or_music_models_are_skipped():
    providers = _openrouter_everything()
    ranked = hm.rank("speak", hm.candidates("speak", providers), "openrouter")
    assert all(not c.model.endswith(":free") and "lyria" not in c.model for c in ranked)
    assert hm._estimate(ranked[0]) <= hm._estimate(ranked[1])
    assert ranked[0].voices


def _statuses(keyed, choices=None, main=("deepseek", "deepseek-v4-pro")):
    return {r["task"]: r for r in hm.statuses(PROVIDERS, set(keyed), choices or {}, main, main)}


def test_statuses_match_the_resolver_and_list_ranked_options():
    rows = _statuses({"deepseek", "openai"})
    for task in hm.TASKS:
        r = resolve(task, ("deepseek", "deepseek-v4-pro"), {"deepseek", "openai"})
        eff = rows[task]["effective"]
        assert (eff or {}).get("model") == r.model and rows[task]["reason"] == r.reason
        ranked = hm.rank(task, hm.candidates(task, hm.usable(PROVIDERS, {"deepseek", "openai"})), "deepseek")
        assert [o["model"] for o in rows[task]["options"]] == [c.model for c in ranked]


def test_statuses_are_served_from_cache_for_the_same_inputs():
    hm._statuses.cache_clear()
    first = _statuses({"openai"})
    second = _statuses({"openai"})
    assert first == second and hm._statuses.cache_info().hits == 1


def test_statuses_follow_key_choice_and_main_model_changes():
    assert not _statuses({"deepseek"})["hear_audio"]["available"]
    assert _statuses({"deepseek", "groq"})["hear_audio"]["effective"]["provider"] == "groq"
    chosen = _statuses({"deepseek", "groq"}, {"hear_audio": {"provider": "groq", "model": "whisper-large-v3"}})
    assert chosen["hear_audio"]["effective"]["model"] == "whisper-large-v3"
    assert chosen["hear_audio"]["configured"]["model"] == "whisper-large-v3"
    native = _statuses({"deepseek"}, main=("anthropic", "claude-opus-5-5"))
    assert native["read_file"]["native"] is True


def test_a_catalog_reload_drops_cached_capabilities_and_statuses():
    _statuses({"openai"})
    model_caps.caps("openai", "gpt-5.5")
    misses = hm._statuses.cache_info().misses
    before = model_caps.generation()
    model_caps.reload()
    assert model_caps.generation() == before + 1
    assert model_caps._caps.cache_info().currsize == 0 and model_caps._provider_specialists.cache_info().currsize == 0
    _statuses({"openai"})
    assert hm._statuses.cache_info().misses == misses + 1


def test_a_lookup_for_a_provider_without_specialists_evaluates_no_other_provider(monkeypatch):
    model_caps.reload()
    seen = []
    real = model_caps.callable_direct
    monkeypatch.setattr(model_caps, "callable_direct", lambda pid, mid: seen.append(pid) or real(pid, mid))
    model_caps.caps("ollama", "gemma-4-31b-it")
    model_caps.specialist("custom", "my-model")
    assert seen == []
    model_caps.caps("deepseek", "deepseek-v4-pro")
    assert set(seen) <= {"deepseek"}
    model_caps.reload()


def test_a_cold_lookup_does_not_import_litellm():
    import subprocess
    import sys

    code = ("import sys; from redcell_core import model_caps; model_caps.caps('ollama', 'gemma-4-31b-it'); "
            "model_caps.caps('custom', 'my-model'); print('litellm' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_an_unlisted_helper_choice_is_used_as_typed():
    r = resolve("see_image", ("deepseek", "deepseek-v4-pro"), {"openai"}, {"provider": "openai", "model": "text-model"})
    assert (r.provider, r.model, r.kind, r.source) == ("openai", "text-model", "chat", "explicit")
    r = resolve("hear_audio", ("deepseek", "deepseek-v4-pro"), {"openai"},
                {"provider": "openai", "model": "acme-transcribe-9"})
    assert r.kind == "transcription"
    r = resolve("hear_audio", ("deepseek", "deepseek-v4-pro"), {"openai"},
                {"provider": "openai", "model": "gpt-4o-mini-transcribe-2099-01-01"})
    assert r.kind == "transcription"
    r = resolve("hear_audio", ("deepseek", "deepseek-v4-pro"), {"openai"}, {"provider": "openai", "model": "text-model"})
    assert r.kind == "chat"
