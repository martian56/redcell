from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet, InvalidToken
from redcell_core.crypto import encrypt
from redcell_core.engine import runner as runner_mod
from redcell_core.engine.planning import runner as planning_runner_mod
from redcell_core.engine.planning import settings as planning_settings_mod
from redcell_core.models import ProviderCredential
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.schemas import LlmFallback, LlmSettings, ProviderKeyStatus


def _foreign_ciphertext(secret: str = "sk-old-secret") -> str:
    return Fernet(Fernet.generate_key()).encrypt(secret.encode()).decode()


class _FakeScalars:
    def __init__(self, rows: list[ProviderCredential]) -> None:
        self._rows = rows

    def all(self) -> list[ProviderCredential]:
        return list(self._rows)


class _FakeSession:
    def __init__(self, rows: dict[str, ProviderCredential]) -> None:
        self._rows = rows

    async def get(self, model: type, key: str) -> ProviderCredential | None:
        return self._rows.get(key)

    async def scalars(self, stmt: object) -> _FakeScalars:
        return _FakeScalars(list(self._rows.values()))


class _Bus:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict]] = []

    async def publish_json(self, channel: str, payload: dict) -> None:
        self.published.append((channel, payload))


@pytest.mark.asyncio
async def test_get_secret_raises_unreadable_credential_error_with_provider_id():
    row = ProviderCredential(
        provider_id="openai",
        api_key_enc=_foreign_ciphertext(),
        api_base=None,
        created_at="2026-01-01T00:00:00Z",
    )
    session = _FakeSession({"openai": row})
    with pytest.raises(creds_repo.UnreadableCredentialError) as exc_info:
        await creds_repo.get_secret(session, "openai")
    assert isinstance(exc_info.value, InvalidToken)
    assert exc_info.value.provider_id == "openai"
    assert str(exc_info.value) == "the saved key for openai can no longer be read, enter it again in Settings"


@pytest.mark.asyncio
async def test_list_status_and_keyed_ids_flag_unreadable_key():
    rows = {
        "anthropic": ProviderCredential(
            provider_id="anthropic",
            api_key_enc=encrypt("sk-good"),
            api_base=None,
            created_at="2026-01-01T00:00:00Z",
        ),
        "openai": ProviderCredential(
            provider_id="openai",
            api_key_enc=_foreign_ciphertext(),
            api_base="https://proxy.example/v1",
            created_at="2026-01-01T00:00:00Z",
        ),
        "custom": ProviderCredential(
            provider_id="custom",
            api_key_enc="",
            api_base="http://vllm:8000/v1",
            created_at="2026-01-01T00:00:00Z",
        ),
    }
    session = _FakeSession(rows)

    statuses = {entry["provider_id"]: entry for entry in await creds_repo.list_status(session)}
    assert statuses["anthropic"] == {
        "provider_id": "anthropic",
        "has_key": True,
        "unreadable": False,
        "api_base": None,
    }
    assert statuses["openai"] == {
        "provider_id": "openai",
        "has_key": False,
        "unreadable": True,
        "api_base": "https://proxy.example/v1",
    }
    assert statuses["custom"] == {
        "provider_id": "custom",
        "has_key": False,
        "unreadable": False,
        "api_base": "http://vllm:8000/v1",
    }
    assert await creds_repo.keyed_ids(session) == {"anthropic"}

    rows["openai"].api_key_enc = encrypt("sk-replaced")
    assert creds_repo.status_of(rows["openai"]) == {
        "provider_id": "openai",
        "has_key": True,
        "unreadable": False,
        "api_base": "https://proxy.example/v1",
    }


def test_provider_key_status_schema_serializes_unreadable():
    status = ProviderKeyStatus(provider_id="openai", has_key=False, unreadable=True)
    dumped = status.model_dump(by_alias=True)
    assert dumped["providerId"] == "openai"
    assert dumped["hasKey"] is False
    assert dumped["unreadable"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(("seen", "posts"), [([], 1), (["op-1"], 0)])
async def test_planning_runner_turn_posts_message_when_provider_key_is_unreadable(monkeypatch, seen, posts):
    bad_row = ProviderCredential(
        provider_id="openai",
        api_key_enc=_foreign_ciphertext(),
        api_base=None,
        created_at="2026-01-01T00:00:00Z",
    )
    fake_db = _FakeSession({"openai": bad_row})
    fake_run = SimpleNamespace(
        id="run-plan-1",
        session_id="sess-plan-1",
        name="Planning",
        kind=planning_runner_mod.runs_repo.PLANNING,
        status=planning_runner_mod.PLANNING_STATUS,
        instruction="plan",
        provider="openai",
        model="gpt-5",
        budget_tokens=0,
        tokens=0,
        planner={"seen": seen},
        plan=[],
    )
    fake_session = SimpleNamespace(
        id="sess-plan-1",
        status=planning_runner_mod.PLANNING_STATUS,
        provider="openai",
        model="gpt-5",
        scope=[],
        targets=[],
        roe=None,
        kind="general",
        source=None,
        brief="",
        interception_mode="autonomous",
        server_id=None,
        proxy_id=None,
        vpn_profile_id=None,
        noise_profile="balanced",
    )
    fake_cfg = SimpleNamespace(
        llm=LlmSettings(provider="openai", model="gpt-5").model_dump(),
        execution={},
    )
    posted: list[tuple[str, str, str, dict | None]] = []

    @asynccontextmanager
    async def fake_scope():
        yield fake_db

    async def fake_chat_create(s, run_id, role, text, card=None, **kwargs):
        posted.append((run_id, role, text, card))
        return SimpleNamespace(id="msg-1", ts="2026-01-01T00:00:01Z")

    monkeypatch.setattr(planning_runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(planning_runner_mod.runs_repo, "get", AsyncMock(return_value=fake_run))
    monkeypatch.setattr(runner_mod.runs_repo, "get", AsyncMock(return_value=fake_run))
    monkeypatch.setattr(planning_runner_mod.sessions_repo, "get", AsyncMock(return_value=fake_session))
    monkeypatch.setattr(runner_mod.sessions_repo, "get", AsyncMock(return_value=fake_session))
    monkeypatch.setattr(planning_runner_mod.settings_repo, "get", AsyncMock(return_value=fake_cfg))
    monkeypatch.setattr(runner_mod.settings_repo, "get", AsyncMock(return_value=fake_cfg))
    monkeypatch.setattr(runner_mod.skills_repo, "effective", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.files_repo, "list_for_session", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.session_servers_repo, "list_for_session", AsyncMock(return_value=[]))
    monkeypatch.setattr(planning_runner_mod.chat_repo, "create", fake_chat_create)

    monkeypatch.setattr(planning_runner_mod.chat_repo, "list_for_run",
                        AsyncMock(return_value=[SimpleNamespace(id="op-1", role="operator")]))
    monkeypatch.setattr(planning_runner_mod.chat_queue, "waiting", AsyncMock(return_value=False))

    bus = _Bus()
    await planning_runner_mod.PlanningRunner(bus, "run-plan-1").turn()

    assert len(posted) == len(bus.published) == posts
    if not posts:
        return
    run_id, role, text, card = posted[0]
    assert run_id == "run-plan-1"
    assert role == "assistant"
    assert "openai" in text
    assert "no longer be read" in text
    assert "Settings" in text
    assert card == {"type": "retry"}
    assert len(bus.published) == 1
    assert bus.published[0][1]["text"] == text
    assert bus.published[0][1]["card"] == {"type": "retry"}


@pytest.mark.asyncio
async def test_run_planning_turn_posts_message_instead_of_failing_silently(monkeypatch):
    fake_run = SimpleNamespace(
        id="run-plan-2",
        kind=planning_runner_mod.runs_repo.PLANNING,
        status=planning_runner_mod.PLANNING_STATUS,
    )
    posted: list[tuple[str, str, dict | None]] = []

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_chat_create(s, run_id, role, text, card=None, **kwargs):
        posted.append((run_id, text, card))
        return SimpleNamespace(id="msg-2", ts="2026-01-01T00:00:02Z")

    async def broken_turn(self):
        raise creds_repo.UnreadableCredentialError("anthropic")

    monkeypatch.setattr(planning_runner_mod.steer, "mark_planning_dirty", AsyncMock(return_value=True))
    monkeypatch.setattr(planning_runner_mod.steer, "acquire_planning", AsyncMock(return_value="token"))
    monkeypatch.setattr(planning_runner_mod.steer, "clear_planning_dirty", AsyncMock(return_value=None))
    monkeypatch.setattr(planning_runner_mod.steer, "planning_dirty", AsyncMock(return_value=False))
    monkeypatch.setattr(planning_runner_mod.steer, "release_planning", AsyncMock(return_value=None))
    monkeypatch.setattr(planning_runner_mod.PlanningRunner, "turn", broken_turn)
    monkeypatch.setattr(planning_runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(planning_runner_mod.runs_repo, "get", AsyncMock(return_value=fake_run))
    monkeypatch.setattr(planning_runner_mod.chat_repo, "create", fake_chat_create)

    bus = _Bus()
    await planning_runner_mod.run_planning_turn(bus, "run-plan-2")

    assert len(posted) == 1
    assert "anthropic" in posted[0][1]
    assert "Settings" in posted[0][1]
    assert posted[0][2] == {"type": "retry"}
    assert len(bus.published) == 1


@pytest.mark.asyncio
async def test_live_runner_reports_unreadable_primary_provider_and_skips_unreadable_fallback(monkeypatch):
    rows = {
        "openai": ProviderCredential(
            provider_id="openai",
            api_key_enc=encrypt("sk-live-primary"),
            api_base=None,
            created_at="2026-01-01T00:00:00Z",
        ),
        "anthropic": ProviderCredential(
            provider_id="anthropic",
            api_key_enc=_foreign_ciphertext(),
            api_base=None,
            created_at="2026-01-01T00:00:00Z",
        ),
    }
    fake_db = _FakeSession(rows)
    fake_run = SimpleNamespace(
        id="run-live-1",
        session_id="sess-live-1",
        name="Live",
        instruction="test",
        provider="openai",
        model="gpt-5",
        budget_tokens=0,
        tokens=0,
        planner=None,
        plan=[],
    )
    fake_session = SimpleNamespace(
        id="sess-live-1",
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
        llm=LlmSettings(
            provider="openai",
            model="gpt-5",
            fallbacks=[LlmFallback(provider="anthropic", model="claude-sonnet-4")],
        ).model_dump(),
        execution={},
    )

    @asynccontextmanager
    async def fake_scope():
        yield fake_db

    monkeypatch.setattr(runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(runner_mod.runs_repo, "get", AsyncMock(return_value=fake_run))
    monkeypatch.setattr(runner_mod.sessions_repo, "get", AsyncMock(return_value=fake_session))
    monkeypatch.setattr(runner_mod.settings_repo, "get", AsyncMock(return_value=fake_cfg))
    monkeypatch.setattr(runner_mod.skills_repo, "effective", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.files_repo, "list_for_session", AsyncMock(return_value=[]))
    monkeypatch.setattr(runner_mod.session_servers_repo, "list_for_session", AsyncMock(return_value=[]))

    r = runner_mod.LiveRunner(_Bus(), "run-live-1")
    r.backend = object()
    r._browser = object()
    monkeypatch.setattr(r, "_ensure_orchestrator", AsyncMock(return_value="orch-1"))

    await r._load()
    assert r.llm is not None
    assert r.llm.cfg.provider == "openai"
    assert r.llm.cfg.api_key == "sk-live-primary"
    assert r.llm.fallbacks == []

    rows["openai"].api_key_enc = _foreign_ciphertext()
    r2 = runner_mod.LiveRunner(_Bus(), "run-live-1")
    r2.backend = object()
    r2._browser = object()
    events: list[tuple[str, str, str]] = []
    messages: list[str] = []

    async def fake_event(agent, kind, text):
        events.append((agent, kind, text))

    async def fake_message(text):
        messages.append(text)
        return {"sent": True}

    monkeypatch.setattr(r2, "_event", fake_event)
    monkeypatch.setattr(r2, "_message_operator", fake_message)

    with pytest.raises(creds_repo.UnreadableCredentialError) as exc_info:
        await r2._load()
    reason = await r2._report_setup_failure(exc_info.value)
    assert "openai" in reason
    assert "could not be decrypted" in reason
    assert "Settings" in reason
    assert len(messages) == 1
    assert "openai" in messages[0]


@pytest.mark.asyncio
async def test_load_catalog_tolerates_unreadable_key_on_keyless_provider(monkeypatch):
    rows = {
        "custom": ProviderCredential(
            provider_id="custom",
            api_key_enc=_foreign_ciphertext(),
            api_base="http://vllm:8000/v1",
            created_at="2026-01-01T00:00:00Z",
        ),
    }
    fake_db = _FakeSession(rows)
    fake_cfg = SimpleNamespace(llm=LlmSettings(provider="openai", model="gpt-5").model_dump())
    fake_providers = [
        SimpleNamespace(id="custom", label="Custom", models=["local"], needs_key=False),
    ]

    monkeypatch.setattr(planning_settings_mod.settings_repo, "get", AsyncMock(return_value=fake_cfg))
    monkeypatch.setattr(planning_settings_mod.providers_repo, "list_all", AsyncMock(return_value=fake_providers))
    monkeypatch.setattr(planning_settings_mod.providers_repo, "available", AsyncMock(return_value=[("custom", "Custom", "local")]))
    monkeypatch.setattr(planning_settings_mod.providers_repo, "ready_ids", AsyncMock(return_value={"custom"}))
    monkeypatch.setattr(planning_settings_mod.servers_repo, "list_all", AsyncMock(return_value=[]))
    monkeypatch.setattr(planning_settings_mod.proxies_repo, "list_all", AsyncMock(return_value=[]))
    monkeypatch.setattr(planning_settings_mod.vpn_repo, "list_all", AsyncMock(return_value=[]))

    catalog = await planning_settings_mod.load_catalog(fake_db)
    assert catalog.keyless["custom"] == "http://vllm:8000/v1"


@pytest.mark.asyncio
async def test_ready_ids_excludes_provider_with_unreadable_key(monkeypatch):
    from redcell_core.repositories import providers as providers_repo
    from redcell_core.repositories import settings as settings_repo

    rows = {
        "anthropic": ProviderCredential(
            provider_id="anthropic",
            api_key_enc=encrypt("sk-good"),
            api_base=None,
            created_at="2026-01-01T00:00:00Z",
        ),
        "openai": ProviderCredential(
            provider_id="openai",
            api_key_enc=_foreign_ciphertext(),
            api_base=None,
            created_at="2026-01-01T00:00:00Z",
        ),
    }
    fake_db = _FakeSession(rows)
    fake_providers = [
        SimpleNamespace(id="anthropic", needs_key=True),
        SimpleNamespace(id="openai", needs_key=True),
        SimpleNamespace(id="ollama", needs_key=False),
    ]
    monkeypatch.setattr(settings_repo, "get", AsyncMock(return_value=SimpleNamespace(llm={})))
    monkeypatch.setattr(providers_repo, "list_all", AsyncMock(return_value=fake_providers))

    ready = await providers_repo.ready_ids(fake_db)
    assert ready == {"anthropic", "ollama"}


@pytest.mark.asyncio
async def test_run_planning_turn_posts_retry_message_on_unexpected_exception(monkeypatch):
    fake_run = SimpleNamespace(
        id="run-plan-3",
        kind=planning_runner_mod.runs_repo.PLANNING,
        status=planning_runner_mod.PLANNING_STATUS,
    )
    posted: list[tuple[str, str, dict | None]] = []

    @asynccontextmanager
    async def fake_scope():
        yield object()

    async def fake_chat_create(s, run_id, role, text, card=None, **kwargs):
        posted.append((run_id, text, card))
        return SimpleNamespace(id="msg-3", ts="2026-01-01T00:00:03Z")

    async def broken_turn(self):
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr(planning_runner_mod.steer, "mark_planning_dirty", AsyncMock(return_value=True))
    monkeypatch.setattr(planning_runner_mod.steer, "acquire_planning", AsyncMock(return_value="token"))
    monkeypatch.setattr(planning_runner_mod.steer, "clear_planning_dirty", AsyncMock(return_value=None))
    monkeypatch.setattr(planning_runner_mod.steer, "planning_dirty", AsyncMock(return_value=False))
    monkeypatch.setattr(planning_runner_mod.steer, "release_planning", AsyncMock(return_value=None))
    monkeypatch.setattr(planning_runner_mod.PlanningRunner, "turn", broken_turn)
    monkeypatch.setattr(planning_runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(planning_runner_mod.runs_repo, "get", AsyncMock(return_value=fake_run))
    monkeypatch.setattr(planning_runner_mod.chat_repo, "create", fake_chat_create)

    bus = _Bus()
    await planning_runner_mod.run_planning_turn(bus, "run-plan-3")

    assert len(posted) == 1
    assert "Try again" in posted[0][1]
    assert "unexpected failure" not in posted[0][1]
    assert posted[0][2] == {"type": "retry"}
    assert len(bus.published) == 1


def test_unreadable_server_proxy_or_vpn_secret_names_the_page_to_fix_it_on():
    text = planning_runner_mod._unreadable_key_message(InvalidToken())
    assert "on the Servers, Proxies or VPN page" in text
    assert "in Settings" not in text


@pytest.mark.asyncio
async def test_unreadable_key_posts_nothing_once_the_run_has_started(monkeypatch):
    run = SimpleNamespace(id="run-plan-4", kind=planning_runner_mod.runs_repo.PLANNING, status="running")
    create = AsyncMock(return_value=SimpleNamespace(id="msg-4", ts="2026-01-01T00:00:04Z"))

    @asynccontextmanager
    async def fake_scope():
        yield object()

    monkeypatch.setattr(planning_runner_mod, "session_scope", fake_scope)
    monkeypatch.setattr(planning_runner_mod.runs_repo, "get", AsyncMock(return_value=run))
    monkeypatch.setattr(planning_runner_mod.chat_repo, "create", create)

    bus = _Bus()
    r = planning_runner_mod.PlanningRunner(bus, "run-plan-4")
    monkeypatch.setattr(r, "_has_new_input", AsyncMock(return_value=True))
    monkeypatch.setattr(r, "_sync_model", AsyncMock(return_value=True))
    monkeypatch.setattr(r, "_load", AsyncMock(side_effect=creds_repo.UnreadableCredentialError("openai")))
    await r.turn()

    create.assert_not_awaited()
    assert bus.published == []


@pytest.mark.asyncio
@pytest.mark.parametrize("turn_error", [None, RuntimeError("turn broke")])
async def test_failed_idle_update_does_not_replace_the_outcome_of_the_turn(monkeypatch, turn_error):
    r = planning_runner_mod.PlanningRunner(_Bus(), "run-plan-5")
    close = AsyncMock()

    async def set_agent(status):
        if status == "idle":
            raise OSError("database went away")

    monkeypatch.setattr(r, "_sync_model", AsyncMock(return_value=True))
    monkeypatch.setattr(r, "_load", AsyncMock())
    monkeypatch.setattr(r, "_set_agent", set_agent)
    monkeypatch.setattr(r, "_turn", AsyncMock(side_effect=turn_error))
    monkeypatch.setattr(r, "_close_probe", close)

    if turn_error is None:
        await r.turn()
    else:
        with pytest.raises(RuntimeError, match="turn broke"):
            await r.turn()
    close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("unreadable", [False, True])
async def test_ready_ids_needs_a_readable_key_for_endpoints_that_can_go_without_one(monkeypatch, unreadable):
    from redcell_core.repositories import providers as providers_repo
    from redcell_core.repositories import settings as settings_repo

    rows = {
        pid: ProviderCredential(
            provider_id=pid, api_key_enc=_foreign_ciphertext() if unreadable else "", api_base="http://vllm:8000/v1", created_at="2026-01-01T00:00:00Z",
        )
        for pid in ("custom", "ollama")
    }
    llm = {"provider": "custom", "api_base": "http://vllm:8000/v1", "api_key": "sk-legacy"}
    fake_providers = [SimpleNamespace(id="custom", needs_key=True), SimpleNamespace(id="ollama", needs_key=False)]
    monkeypatch.setattr(settings_repo, "get", AsyncMock(return_value=SimpleNamespace(llm=llm)))
    monkeypatch.setattr(providers_repo, "list_all", AsyncMock(return_value=fake_providers))

    assert await providers_repo.ready_ids(_FakeSession(rows)) == (set() if unreadable else {"custom", "ollama"})
