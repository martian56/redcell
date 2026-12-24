"""Fetch and store a plugin. Shared by the plugin routes and the default plugin install."""

from __future__ import annotations

import asyncio

from redcell_core.models import Plugin
from redcell_core.repositories import plugins as plugins_repo
from redcell_core.skills.plugins import PluginBundle, PluginError, PluginSkill, read_plugin
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from . import plugin_source
from .plugin_source import SourceError


class PluginConflict(SourceError):
    """The plugin, or one of its skills, is already stored."""

    def __init__(self, message: str) -> None:
        super().__init__(message, 409)


async def read(data: bytes, default_name: str, choice: str = "") -> PluginBundle:
    try:
        return await asyncio.to_thread(read_plugin, data, default_name, choice)
    except PluginError as exc:
        raise SourceError(f"This plugin cannot be imported: {exc}.") from exc


async def fetch(source_text: str, commit: str | None = None,
                choice: str = "") -> tuple[PluginBundle, str, str]:
    """The plugin, its source label and the commit it was read from."""
    source = plugin_source.parse_source(source_text)
    pinned = commit or await plugin_source.resolve_commit(source)
    data = await plugin_source.download(source, pinned)
    return await read(data, source.repo, choice), str(source), pinned


async def install(s: AsyncSession, bundle: PluginBundle, *, source: str, commit: str,
                  names: list[str]) -> tuple[Plugin, list[PluginSkill], list[tuple[str, str]]]:
    """Store the named skills that can be used. Returns the plugin, what was stored and what was skipped."""
    if bundle.undecided:
        raise SourceError("This repository lists several plugins. Choose one of them to install.")
    if await plugins_repo.get_by_name(s, bundle.name) is not None:
        raise PluginConflict(f"A plugin named {bundle.name} is already installed. Update it, or remove it first.")
    chosen, skipped = plugins_repo.choose(bundle.skills, names, await plugins_repo.collisions(s))
    if not chosen:
        reasons = "; ".join(f"{name}: {reason}" for name, reason in skipped[:5])
        raise SourceError(f"None of the chosen skills can be installed. {reasons}.")
    try:
        plugin = await plugins_repo.install(s, bundle, source=source, commit=commit, skills=chosen)
    except IntegrityError as exc:
        raise PluginConflict("A plugin or playbook with the same name was added meanwhile. "
                             "Preview the plugin again.") from exc
    return plugin, chosen, skipped
