"""Global settings and provider catalog."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from redcell_core import helper_models, model_caps, model_info
from redcell_core.repositories import provider_credentials as creds_repo
from redcell_core.repositories import providers as providers_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import secrets as secrets_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.schemas import (
    AvailableModel,
    DismissActionInput,
    HelperModelRef,
    HelperStatus,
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

router = APIRouter(tags=["settings"], dependencies=[Depends(current_user)])


@router.get("/settings", response_model=Settings)
async def get_settings(s: AsyncSession = Depends(db)) -> Settings:
    row = await settings_repo.get(s)
    return Settings(llm=row.llm, execution=row.execution, scope=row.scope, proxy=row.proxy,
                    report=row.report or {}, notifications=row.notifications or {})


@router.post("/settings", response_model=Settings)
async def save_settings(body: Settings, s: AsyncSession = Depends(db)) -> Settings:
    row = await settings_repo.save(s, body.model_dump())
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
    row = await creds_repo.set_key(s, body.provider_id, body.api_key, body.api_base)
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
    return [AvailableModel(**model_info.describe(pid, label, m)) for pid, label, m in await providers_repo.available(s)]


@router.get("/models/catalog", response_model=list[AvailableModel])
async def model_catalog(s: AsyncSession = Depends(db)) -> list[AvailableModel]:
    """Every catalog model of every provider, with its prices, context window and modalities,
    so the console can describe any model it shows, keyed or not."""
    out: list[AvailableModel] = []
    for p in await providers_repo.list_all(s):
        out += [AvailableModel(**model_info.describe(p.id, p.label, m)) for m in p.models or []]
        out += [AvailableModel(**model_info.describe(p.id, p.label, c.model)) for c in model_caps.specialists(p.id)]
    return out


# ---- helper models: who reads images, documents, audio and video for the main model ----
@router.get("/capabilities/helpers", response_model=list[HelperStatus])
async def helper_capabilities(provider: str | None = Query(None), model: str | None = Query(None),
                              run_id: str | None = Query(None, alias="runId"),
                              s: AsyncSession = Depends(db)) -> list[HelperStatus]:
    """For each helper task: the operator's choice, the model that would do it now, and why.
    The main model is the run's when a run is named, else the one given, else the default."""
    _, _, _, main = await helper_models.context(s)
    if run_id:
        run = await runs_repo.get(s, run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        main = (run.provider or main[0], run.model or main[1])
    elif provider and model:
        main = (provider, model)
    resolved, providers, keyed, choices = await helper_models.resolve_all(s, main)
    labels = {p.id: p.label for p in providers}
    usable = helper_models.usable(providers, keyed)
    out: list[HelperStatus] = []
    for task in helper_models.TASKS:
        r = resolved[task]
        choice = choices.get(task) or None
        options = helper_models.rank(task, helper_models.candidates(task, usable), main[0])
        out.append(HelperStatus(
            task=task, label=helper_models.LABELS[task],
            configured=(HelperModelRef(**choice) if choice and (choice.get("main") or (choice.get("provider")
                        and choice.get("model"))) else None),
            effective=HelperModelRef(provider=r.provider, model=r.model) if r.available else None,
            native=r.native, available=r.available, main_unknown=r.main_unknown, reason=r.reason,
            enable_with=list(r.enable_with),
            options=[AvailableModel(**model_info.describe(c.provider, labels.get(c.provider, c.provider), c.model))
                     for c in options],
        ))
    return out
