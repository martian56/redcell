from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.llm import LlmClient, has_usable_credentials, resolve_provider_credentials
from redcell_core.schemas import LlmSettings


@pytest.mark.parametrize(
    ("provider", "stored", "base", "expected"),
    [
        (
            "ollama",
            ("", "http://cred-ollama:11434"),
            LlmSettings(provider="ollama", model="llama3", api_base="http://settings-ollama:11434"),
            ("", "http://cred-ollama:11434"),
        ),
        (
            "ollama",
            ("", None),
            LlmSettings(provider="ollama", model="llama3", api_base="http://settings-ollama:11434"),
            ("", "http://settings-ollama:11434"),
        ),
        (
            "ollama",
            ("", None),
            LlmSettings(provider="openai", model="gpt-5", api_key="sk-settings", api_base="https://proxy.test/v1"),
            ("", None),
        ),
        (
            "custom",
            ("", "http://cred-custom:8080/v1"),
            LlmSettings(provider="custom", model="local", api_base="http://settings-custom:8080/v1"),
            ("", "http://cred-custom:8080/v1"),
        ),
        (
            "custom",
            ("", "http://same-custom:8080/v1"),
            LlmSettings(
                provider="custom",
                model="local",
                api_key="sk-legacy-custom",
                api_base="http://same-custom:8080/v1",
            ),
            ("sk-legacy-custom", "http://same-custom:8080/v1"),
        ),
        (
            "custom",
            ("", "http://new-custom:8080/v1"),
            LlmSettings(
                provider="custom",
                model="local",
                api_key="sk-legacy-custom",
                api_base="http://old-custom:8080/v1",
            ),
            ("", "http://new-custom:8080/v1"),
        ),
        (
            "openai",
            ("sk-stored", None),
            LlmSettings(provider="openai", model="gpt-5", api_key="sk-settings", api_base="https://proxy.test/v1"),
            ("sk-stored", None),
        ),
        (
            "openai",
            ("sk-stored", "https://cred-proxy.test/v1"),
            LlmSettings(provider="openai", model="gpt-5", api_key="sk-settings", api_base="https://proxy.test/v1"),
            ("sk-stored", "https://cred-proxy.test/v1"),
        ),
        (
            "openai",
            ("", None),
            LlmSettings(provider="openai", model="gpt-5", api_key="sk-settings", api_base="https://proxy.test/v1"),
            ("sk-settings", "https://proxy.test/v1"),
        ),
    ],
)
def test_resolve_provider_credentials(provider, stored, base, expected):
    assert resolve_provider_credentials(provider, stored[0], stored[1], base) == expected


def test_resolve_provider_credentials_inherits_same_provider_proxy_when_opted_in():
    base = LlmSettings(provider="openai", model="gpt-5", api_key="sk-settings", api_base="https://proxy.test/v1")
    assert (
        resolve_provider_credentials("openai", "sk-stored", None, base, inherit_same_provider_base=True)
        == ("sk-stored", "https://proxy.test/v1")
    )
    assert (
        resolve_provider_credentials("anthropic", "sk-anth", None, base, inherit_same_provider_base=True)
        == ("sk-anth", None)
    )


def test_resolve_provider_credentials_matches_trailing_slash_for_custom_legacy_key():
    base = LlmSettings(
        provider="custom",
        model="local",
        api_key="sk-legacy-custom",
        api_base="http://same-custom:8080/v1/",
    )
    assert resolve_provider_credentials("custom", "", "http://same-custom:8080/v1", base) == (
        "sk-legacy-custom",
        "http://same-custom:8080/v1",
    )


@pytest.mark.parametrize(
    ("provider", "api_key", "api_base", "expected"),
    [
        ("ollama", "", None, True),
        ("ollama", "", "http://cred-ollama:11434", True),
        ("custom", "", None, False),
        ("custom", "", "http://cred-custom:8080/v1", True),
        ("custom", "sk-custom", None, False),
        ("custom", "sk-custom", "http://cred-custom:8080/v1", True),
        ("openai", "", None, False),
        ("openai", "sk-openai", None, True),
    ],
)
def test_has_usable_credentials(provider, api_key, api_base, expected):
    assert has_usable_credentials(provider, api_key, api_base) is expected


@pytest.mark.asyncio
async def test_llm_client_rejects_custom_provider_without_api_base(monkeypatch):
    called = False

    async def fail_load():
        nonlocal called
        called = True
        raise AssertionError("litellm should not be loaded without a custom api_base")

    monkeypatch.setattr("redcell_core.engine.llm.load_litellm", fail_load)
    client = LlmClient(LlmSettings(provider="custom", model="local", api_key="sk-real", api_base=None))
    with pytest.raises(ValueError, match="api_base"):
        await client.complete([{"role": "user", "content": "ping"}])
    assert called is False

    keyless_openai = LlmClient(
        LlmSettings(provider="openai", model="gpt-5", api_key="", api_base="https://proxy.test/v1")
    )
    with pytest.raises(ValueError, match="No API key configured for provider openai"):
        await keyless_openai.complete([{"role": "user", "content": "ping"}])
    assert called is False


def test_llm_client_kwargs_sets_placeholder_key_for_keyless_custom_endpoint():
    client = LlmClient(LlmSettings(provider="custom", model="local", api_key="", api_base="http://vllm:8000/v1"))
    kw = client._kwargs()
    assert kw["api_base"] == "http://vllm:8000/v1"
    assert kw["api_key"] == "not-required"


def test_llm_client_kwargs_keeps_real_key_and_avoids_placeholder_without_custom_endpoint():
    auth_custom = LlmClient(
        LlmSettings(provider="custom", model="local", api_key="sk-real", api_base="http://vllm:8000/v1")
    )
    assert auth_custom._kwargs()["api_key"] == "sk-real"

    unresolved_custom = LlmClient(LlmSettings(provider="custom", model="local", api_key="", api_base=None))
    assert "api_key" not in unresolved_custom._kwargs()

    keyless_ollama = LlmClient(LlmSettings(provider="ollama", model="llama3", api_key="", api_base=None))
    ollama_kw = keyless_ollama._kwargs()
    assert ollama_kw["api_base"] == "http://localhost:11434"
    assert "api_key" not in ollama_kw


@pytest.mark.asyncio
async def test_live_runner_load_honours_saved_ollama_endpoint_when_default(monkeypatch):
    r = runner_mod.LiveRunner(object(), "run-ollama")
    r.backend = object()
    r._browser = object()
    fake_run = SimpleNamespace(
        id="run-ollama",
        session_id="sess-ollama",
        name="run",
        instruction="test",
        provider=None,
        model=None,
        budget_tokens=0,
        tokens=0,
        planner=None,
        plan=[],
    )
    fake_session = SimpleNamespace(
        id="sess-ollama",
        scope=[],
        targets=[],
        roe=None,
        kind="network",
        source=None,
        brief="",
        interception_mode="autonomous",
        server_id=None,
        proxy_id=None,
        vpn_profile_id=None,
        noise_profile="balanced",
    )
    fake_cfg = SimpleNamespace(
        llm=LlmSettings(provider="ollama", model="llama3", api_base="http://settings-ollama:11434").model_dump(),
        execution={},
    )

    @asynccontextmanager
    async def fake_scope():
        yield object()

    monkeypatch.setattr(runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(runner_mod.runs_repo, "get", AsyncMock(return_value=fake_run))
    monkeypatch.setattr(runner_mod.sessions_repo, "get", AsyncMock(return_value=fake_session))
    monkeypatch.setattr(runner_mod.settings_repo, "get", AsyncMock(return_value=fake_cfg))
    monkeypatch.setattr(runner_mod.skills_repo, "effective", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.files_repo, "list_for_session", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.session_servers_repo, "list_for_session", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.creds_repo, "get_secret", AsyncMock(return_value=("", "http://cred-ollama:11434")))
    monkeypatch.setattr(r, "_ensure_orchestrator", AsyncMock(return_value="orch-1"))

    await r._load()

    assert r.llm is not None
    assert r.llm.cfg.provider == "ollama"
    assert r.llm.cfg.api_base == "http://cred-ollama:11434"
