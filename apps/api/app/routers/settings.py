"""Global settings and provider catalog."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from redcell_core import embed_model, helper_models, model_caps, model_info, queue, reindex
from redcell_core.embedding_scores import LOCAL
from redcell_core.engine import embeddings
from redcell_core.logs import get_logger
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import providers as providers_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import secrets as secrets_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.schemas import (
    AvailableModel,
    DismissActionInput,
    EmbeddingOption,
    EmbeddingStatus,
    HelperStatus,
    LlmSettings,
    NgrokStatus,
    NgrokTokenInput,
    ProviderCatalogEntry,
    ProviderKeyInput,
    ProviderKeyStatus,
    Settings,
    SetupStatus,
)
from redcell_core.security import current_user
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db
from ..model_choice import check_models, chosen_models

router = APIRouter(tags=["settings"], dependencies=[Depends(current_user)])

_log = get_logger("api.settings")


async def _embedding_state(s: AsyncSession) -> tuple[str, bool]:
    target = await embeddings.target_for(s)
    return target.label, target.ready


async def _index_if_changed(s: AsyncSession, before: tuple[str, bool]) -> None:
    if await _embedding_state(s) == before:
        return
    await s.commit()
    try:
        await queue.enqueue("reindex_embeddings")
    except Exception as exc:
        _log.warning("could not start indexing now, the worker does it within ten minutes: %s", type(exc).__name__)


@router.get("/settings", response_model=Settings)
async def get_settings(s: AsyncSession = Depends(db)) -> Settings:
    row = await settings_repo.get(s)
    return Settings(llm=row.llm, execution=row.execution, scope=row.scope, proxy=row.proxy,
                    report=row.report or {}, notifications=row.notifications or {})


@router.post("/settings", response_model=Settings)
async def save_settings(body: Settings, s: AsyncSession = Depends(db)) -> Settings:
    saved = chosen_models(LlmSettings(**((await settings_repo.get(s)).llm or {})))
    await check_models(s, [m for m in chosen_models(body.llm) if m not in saved])
    before = await _embedding_state(s)
    row = await settings_repo.save(s, body.model_dump())
    await _index_if_changed(s, before)
    return Settings(llm=row.llm, execution=row.execution, scope=row.scope, proxy=row.proxy,
                    report=row.report or {}, notifications=row.notifications or {})


@router.get("/providers", response_model=list[ProviderCatalogEntry])
async def providers(s: AsyncSession = Depends(db)) -> list[ProviderCatalogEntry]:
    return [ProviderCatalogEntry(id=p.id, label=p.label, models=p.models, needs_key=p.needs_key)
            for p in await providers_repo.list_all(s)]


# ---- per-provider API keys (Fernet-encrypted at rest) ----
@router.get("/provider-keys", response_model=list[ProviderKeyStatus])
async def list_provider_keys(s: AsyncSession = Depends(db)) -> list[ProviderKeyStatus]:
    return [ProviderKeyStatus(provider_id=x["provider_id"], has_key=x["has_key"], api_base=x["api_base"])
            for x in await creds_repo.list_status(s)]


@router.post("/provider-keys", response_model=ProviderKeyStatus)
async def set_provider_key(body: ProviderKeyInput, s: AsyncSession = Depends(db)) -> ProviderKeyStatus:
    before = await _embedding_state(s)
    row = await creds_repo.set_key(s, body.provider_id, body.api_key, body.api_base)
    await _index_if_changed(s, before)
    return ProviderKeyStatus(provider_id=row.provider_id, has_key=bool(row.api_key_enc), api_base=row.api_base)


@router.delete("/provider-keys/{provider_id}", status_code=204)
async def remove_provider_key(provider_id: str, s: AsyncSession = Depends(db)) -> None:
    await creds_repo.delete(s, provider_id)


# ---- ngrok auth token (Fernet-encrypted at rest) ----
@router.get("/integrations/ngrok", response_model=NgrokStatus)
async def ngrok_status(s: AsyncSession = Depends(db)) -> NgrokStatus:
    return NgrokStatus(configured=await secrets_repo.has_secret(s, secrets_repo.NGROK_AUTHTOKEN))


@router.post("/integrations/ngrok", response_model=NgrokStatus)
async def set_ngrok_token(body: NgrokTokenInput, s: AsyncSession = Depends(db)) -> NgrokStatus:
    token = body.token.strip()
    if len(token) < 20 or " " in token:
        raise HTTPException(status_code=422, detail="that does not look like an ngrok auth token")
    await secrets_repo.set_secret(s, secrets_repo.NGROK_AUTHTOKEN, token)
    return NgrokStatus(configured=True)


@router.delete("/integrations/ngrok", status_code=204)
async def clear_ngrok_token(s: AsyncSession = Depends(db)) -> None:
    await secrets_repo.delete_secret(s, secrets_repo.NGROK_AUTHTOKEN)


# ---- onboarding / recommended actions ----
@router.get("/setup-status", response_model=SetupStatus)
async def setup_status(s: AsyncSession = Depends(db)) -> SetupStatus:
    keyed = await creds_repo.keyed_ids(s)
    cfg = await settings_repo.get(s)
    has_ai = bool(keyed) or bool((cfg.llm or {}).get("api_key"))
    has_ngrok = await secrets_repo.has_secret(s, secrets_repo.NGROK_AUTHTOKEN)
    dismissed = await settings_repo.dismissed_actions(s)
    return SetupStatus(has_ai_key=has_ai, has_ngrok=has_ngrok, dismissed=dismissed)


@router.post("/setup-status/dismiss", response_model=SetupStatus)
async def dismiss_setup_action(body: DismissActionInput, s: AsyncSession = Depends(db)) -> SetupStatus:
    await settings_repo.dismiss_action(s, body.action)
    return await setup_status(s)


# ---- models available to the operator (keyed + keyless providers) ----
@router.get("/models/available", response_model=list[AvailableModel])
async def available_models(s: AsyncSession = Depends(db)) -> list[AvailableModel]:
    rows = await providers_repo.available(s)
    return await asyncio.to_thread(lambda: [AvailableModel(**model_info.describe(pid, label, m))
                                            for pid, label, m in rows])


@router.get("/models/catalog", response_model=list[AvailableModel])
async def model_catalog(s: AsyncSession = Depends(db)) -> list[AvailableModel]:
    """Every catalog model of every provider, with its prices, context window and modalities,
    so the console can describe any model it shows, keyed or not."""
    entries = [(p.id, p.label, tuple(p.models or [])) for p in await providers_repo.list_all(s)]
    return await asyncio.to_thread(_catalog_models, entries)


def _catalog_models(entries: list[tuple[str, str, tuple[str, ...]]]) -> list[AvailableModel]:
    out: list[AvailableModel] = []
    for pid, label, models in entries:
        out += [AvailableModel(**model_info.describe(pid, label, m)) for m in models]
        out += [AvailableModel(**model_info.describe(pid, label, c.model)) for c in model_caps.specialists(pid)]
    return out


# ---- helper models: who reads images, documents, audio and video for the main model ----
@router.get("/capabilities/helpers", response_model=list[HelperStatus])
async def helper_capabilities(provider: str | None = Query(None), model: str | None = Query(None),
                              run_id: str | None = Query(None, alias="runId"),
                              s: AsyncSession = Depends(db)) -> list[HelperStatus]:
    """For each helper task: the operator's choice, the model that would do it now, and why.
    The main model is the run's when a run is named, else the one given, else the default."""
    providers, keyed, choices, default = await helper_models.context(s)
    main = default
    if run_id:
        run = await runs_repo.get(s, run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        main = (run.provider or main[0], run.model or main[1])
    elif provider and model:
        main = (provider, model)
    rows = await asyncio.to_thread(helper_models.statuses, providers, keyed, choices, default, main)
    return [HelperStatus(**row) for row in rows]


# ---- embeddings: the model that indexes the knowledge base ----
def _embedding_option(provider: str, label: str, model: str) -> EmbeddingOption:
    return EmbeddingOption(**model_info.describe(provider, label, model),
                           dimension=model_caps.caps(provider, model).dimension)


def _embedding_options(providers: list[helper_models.ProviderInfo], keyed: set[str]) -> list[EmbeddingOption]:
    return [_embedding_option(p.id, p.label, c.model)
            for p in providers if p.id in keyed or p.id in embeddings.KEYLESS
            for c in model_caps.specialists(p.id) if c.kind == "embedding"]


@router.get("/capabilities/embeddings", response_model=EmbeddingStatus)
async def embedding_capabilities(s: AsyncSession = Depends(db)) -> EmbeddingStatus:
    """The embedding choice in Settings, the model that embeds now, and every model the operator could pick."""
    providers, keyed, _, _ = await helper_models.context(s)
    llm = LlmSettings(**((await settings_repo.get(s)).llm or {}))
    target = await embeddings.target_for(s)
    reason = await reindex.problem(target)
    options = await asyncio.to_thread(_embedding_options, providers, keyed)
    local = EmbeddingOption(provider=LOCAL, provider_label="Runs on this server", model=embed_model.NAME,
                            price_note="free", dimension=embed_model.DIMENSION)
    label = next((p.label for p in providers if p.id == target.provider), target.provider)
    effective = local if target.provider == LOCAL else _embedding_option(target.provider, label, target.model)
    return EmbeddingStatus(configured=llm.embedding, effective=effective, local=local, available=not reason,
                           reason=reason, options=options)
