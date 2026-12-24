from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AppSettings
from ..schemas import Settings as SettingsSchema


async def get(s: AsyncSession) -> AppSettings:
    row = await s.get(AppSettings, "global")
    if row is None:
        defaults = SettingsSchema()
        row = AppSettings(
            id="global",
            llm=defaults.llm.model_dump(),
            execution=defaults.execution.model_dump(),
            scope=defaults.scope.model_dump(),
            proxy=defaults.proxy.model_dump(),
            report=defaults.report.model_dump(),
            notifications=defaults.notifications.model_dump(),
        )
        s.add(row)
        await s.flush()
    return row


async def save(s: AsyncSession, data: dict) -> AppSettings:
    row = await get(s)
    row.llm = data.get("llm", row.llm)
    row.execution = data.get("execution", row.execution)
    row.scope = data.get("scope", row.scope)
    row.proxy = data.get("proxy", row.proxy)
    row.report = data.get("report", row.report)
    row.notifications = data.get("notifications", row.notifications)
    await s.flush()
    return row


async def _locked(s: AsyncSession) -> AppSettings:
    await get(s)
    return await s.get_one(AppSettings, "global", with_for_update=True, populate_existing=True)


async def dismissed_actions(s: AsyncSession) -> list[str]:
    row = await get(s)
    return list((row.onboarding or {}).get("dismissed", []))


async def dismiss_action(s: AsyncSession, key: str) -> list[str]:
    row = await _locked(s)
    dismissed = list((row.onboarding or {}).get("dismissed", []))
    if key not in dismissed:
        dismissed.append(key)
    row.onboarding = {**(row.onboarding or {}), "dismissed": dismissed}
    await s.flush()
    return dismissed


async def handled_default_plugins(s: AsyncSession, *, lock: bool = False) -> list[str]:
    row = await _locked(s) if lock else await get(s)
    return list((row.onboarding or {}).get("default_plugins", []))


async def mark_default_plugin(s: AsyncSession, key: str) -> None:
    row = await _locked(s)
    handled = list((row.onboarding or {}).get("default_plugins", []))
    if key not in handled:
        row.onboarding = {**(row.onboarding or {}), "default_plugins": [*handled, key]}
        await s.flush()
