"""Checks a model the operator chose: a provider REDCELL knows and a clean id, in the catalog or not."""

from __future__ import annotations

from fastapi import HTTPException
from redcell_core import model_ids
from redcell_core.repositories import providers as providers_repo
from redcell_core.schemas import LlmSettings
from sqlalchemy.ext.asyncio import AsyncSession


def _unknown(provider: str) -> HTTPException:
    return HTTPException(422, f"There is no provider with id {provider[:80]}.")


async def check_provider(s: AsyncSession, provider: str) -> None:
    if provider not in {p.id for p in await providers_repo.list_all(s)}:
        raise _unknown(provider)


async def check_models(s: AsyncSession, choices: list[tuple[str | None, str]]) -> None:
    if not choices:
        return
    known = {p.id for p in await providers_repo.list_all(s)}
    for provider, model in choices:
        if provider and provider not in known:
            raise _unknown(provider)
        if bad := model_ids.problem(model):
            raise HTTPException(422, bad)


def chosen_models(llm: LlmSettings) -> list[tuple[str, str]]:
    helpers = [(h.provider, h.model) for h in llm.helpers.values() if not h.main and (h.provider or h.model)]
    return [(llm.provider, llm.model), *((f.provider, f.model) for f in llm.fallbacks), *helpers]
