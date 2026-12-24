"""Install the default plugins once, in the background, after the API starts."""

from __future__ import annotations

import asyncio

from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.logs import get_logger
from redcell_core.repositories import plugins as plugins_repo
from redcell_core.repositories import settings as settings_repo
from sqlalchemy.exc import IntegrityError

from . import plugin_install, plugin_source
from .plugin_install import PluginConflict

TIMEOUT = 30.0

log = get_logger("plugins")


async def _install(entry: str) -> None:
    source = plugin_source.parse_source(entry)
    key = f"{source.owner}/{source.repo}".lower()
    async with session_scope() as s:
        if key in await settings_repo.handled_default_plugins(s):
            return
    bundle, label, commit = await plugin_install.fetch(entry)
    try:
        async with session_scope() as s:
            if key in await settings_repo.handled_default_plugins(s, lock=True):
                return
            if await plugins_repo.get_by_name(s, bundle.name) is None:
                plugin, chosen, skipped = await plugin_install.install(
                    s, bundle, source=label, commit=commit, names=[k.name for k in bundle.skills])
                await plugins_repo.set_enabled(s, plugin, True)
                done = f"installed the default plugin {label} with {len(chosen)} skills, {len(skipped)} skipped"
            else:
                done = f"the default plugin {label} is already installed and was left as it is"
            await settings_repo.mark_default_plugin(s, key)
    except (PluginConflict, IntegrityError):
        async with session_scope() as s:
            if await plugins_repo.get_by_name(s, bundle.name) is None:
                raise
            await settings_repo.mark_default_plugin(s, key)
        done = f"the default plugin {label} was installed by someone else meanwhile and was left as it is"
    log.info(done)


async def install_defaults() -> None:
    """Install each configured plugin that was not handled before. Never raises on failure."""
    entries = [e.strip() for e in settings.default_plugins.split(",") if e.strip()]
    try:
        async with asyncio.timeout(TIMEOUT):
            for entry in entries:
                try:
                    await _install(entry)
                except (PluginConflict, IntegrityError):
                    log.debug("the default plugin %s was added by someone else meanwhile", entry)
                except Exception as exc:
                    log.warning("could not install the default plugin %s, the next start will try again: %s",
                                entry, exc or type(exc).__name__)
    except TimeoutError:
        log.warning("installing the default plugins took longer than %d seconds, the next start will try again",
                    TIMEOUT)
