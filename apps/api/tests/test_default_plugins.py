"""Default plugin install on first start. GitHub is never called."""

import asyncio
import io
import json
import zipfile

import pytest
from app import default_plugins, main, plugin_source
from app.plugin_source import SourceError
from redcell_core import seed
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.models import Plugin, SkillRecord
from redcell_core.repositories import plugins as plugins_repo
from redcell_core.repositories import settings as settings_repo
from redcell_core.repositories import skills as skills_repo
from redcell_core.skills import clear_cache
from redcell_core.skills.plugins import read_plugin
from sqlalchemy import delete

SOURCE = "acme/lab-skills"
COMMIT = "a" * 40


def _skill(name: str) -> str:
    return f"---\nname: {name}\ndescription: About {name}.\n---\n\nDo the thing.\n"


def _zip(skills: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("top/.redcell-plugin/plugin.json", json.dumps({"name": "lab-skills", "version": "1.0.0"}))
        for slug, text in skills.items():
            z.writestr(f"top/skills/{slug}/SKILL.md", text)
    return out.getvalue()


ARCHIVE = _zip({"graphql": _skill("graphql-notes"), "jwt": _skill("jwt-notes"),
                "sqli": _skill("sql-injection-testing"), "bad": "no frontmatter"})


async def _reset():
    async with session_scope() as s:
        await s.execute(delete(SkillRecord))
        await s.execute(delete(Plugin))
        (await settings_repo.get(s)).onboarding = {}
    clear_cache()


@pytest.fixture(autouse=True)
async def _clean():
    await seed.bootstrap()
    await _reset()
    yield
    await _reset()


@pytest.fixture
def github(monkeypatch):
    state = {"data": ARCHIVE, "calls": 0}

    async def resolve(source):
        state["calls"] += 1
        return COMMIT

    async def download(source, commit):
        return state["data"]

    monkeypatch.setattr(plugin_source, "resolve_commit", resolve)
    monkeypatch.setattr(plugin_source, "download", download)
    monkeypatch.setattr(settings, "default_plugins", SOURCE)
    return state


@pytest.fixture
def warnings(monkeypatch):
    seen = []
    monkeypatch.setattr(default_plugins.log, "warning", lambda text, *args: seen.append(text % args))
    return seen


async def _plugins():
    async with session_scope() as s:
        return await plugins_repo.list_all(s)


async def _handled():
    async with session_scope() as s:
        return await settings_repo.handled_default_plugins(s)


async def test_first_start_installs_the_plugin_switched_on(github, warnings):
    await default_plugins.install_defaults()
    [plugin] = await _plugins()
    assert (plugin.name, plugin.source, plugin.commit, plugin.enabled) == ("lab-skills", SOURCE, COMMIT, True)
    async with session_scope() as s:
        rows = {row.name: row.enabled for row in await plugins_repo.skills_of(s, plugin.id)}
        offered = {k.name for k in await skills_repo.effective(s)}
    assert rows == {"graphql-notes": True, "jwt-notes": True}
    assert {"graphql-notes", "jwt-notes"} <= offered
    assert await _handled() == [SOURCE]
    assert warnings == []


@pytest.mark.parametrize("error", [SourceError("Could not reach GitHub.", 502), RuntimeError("boom")])
async def test_a_failed_fetch_warns_once_and_is_tried_again(github, warnings, monkeypatch, error):
    async def fail(source):
        raise error

    with monkeypatch.context() as m:
        m.setattr(plugin_source, "resolve_commit", fail)
        await default_plugins.install_defaults()
    assert len(warnings) == 1 and SOURCE in warnings[0] and str(error) in warnings[0]
    assert await _plugins() == [] and await _handled() == []
    await default_plugins.install_defaults()
    assert len(await _plugins()) == 1


async def test_a_bad_archive_leaves_no_marker(github, warnings):
    github["data"] = b"nope"
    await default_plugins.install_defaults()
    assert len(warnings) == 1
    assert await _plugins() == [] and await _handled() == []


async def test_a_slow_fetch_is_given_up(github, warnings, monkeypatch):
    async def hang(source):
        await asyncio.Event().wait()

    monkeypatch.setattr(plugin_source, "resolve_commit", hang)
    monkeypatch.setattr(default_plugins, "TIMEOUT", 0.5)
    await default_plugins.install_defaults()
    assert len(warnings) == 1
    assert await _handled() == []


async def test_a_slow_source_does_not_use_up_the_time_of_the_next_one(github, warnings, monkeypatch):
    resolve = plugin_source.resolve_commit

    async def slow_first(source):
        if source.repo == "slow":
            await asyncio.Event().wait()
        return await resolve(source)

    monkeypatch.setattr(plugin_source, "resolve_commit", slow_first)
    monkeypatch.setattr(settings, "default_plugins", f"acme/slow, {SOURCE}")
    monkeypatch.setattr(default_plugins, "TIMEOUT", 2)
    await default_plugins.install_defaults()
    assert len(warnings) == 1 and "acme/slow" in warnings[0]
    assert await _handled() == [SOURCE]


async def test_a_second_start_does_nothing(github):
    await default_plugins.install_defaults()
    [first] = await _plugins()
    await default_plugins.install_defaults()
    assert [p.id for p in await _plugins()] == [first.id]
    assert github["calls"] == 1


async def test_a_removed_plugin_stays_removed(github):
    await default_plugins.install_defaults()
    async with session_scope() as s:
        await settings_repo.dismiss_action(s, "server")
        [plugin] = await plugins_repo.list_all(s)
        await plugins_repo.delete(s, plugin)
    await default_plugins.install_defaults()
    assert await _plugins() == []
    assert github["calls"] == 1
    async with session_scope() as s:
        assert await settings_repo.dismissed_actions(s) == ["server"]


async def test_a_plugin_added_by_hand_is_left_as_it_is(github, warnings):
    bundle = read_plugin(ARCHIVE, "lab-skills")
    async with session_scope() as s:
        await plugins_repo.install(s, bundle, source="zip:mine.zip", commit="sha256:x", skills=bundle.skills[:1])
    await default_plugins.install_defaults()
    [plugin] = await _plugins()
    assert (plugin.source, plugin.enabled) == ("zip:mine.zip", False)
    assert await _handled() == [SOURCE]
    assert warnings == []


async def test_processes_starting_together_install_it_once(github, warnings):
    await asyncio.gather(*(default_plugins.install_defaults() for _ in range(4)))
    assert len(await _plugins()) == 1
    assert await _handled() == [SOURCE]
    assert warnings == []


async def test_a_lost_race_with_another_install_is_quiet(github, warnings, monkeypatch):
    bundle = read_plugin(ARCHIVE, "lab-skills")
    collisions = plugins_repo.collisions

    async def beaten(s, plugin_id=None):
        taken = await collisions(s, plugin_id)
        async with session_scope() as other:
            await plugins_repo.install(other, bundle, source=SOURCE, commit=COMMIT, skills=bundle.skills[:1])
        return taken

    monkeypatch.setattr(plugins_repo, "collisions", beaten)
    await default_plugins.install_defaults()
    [plugin] = await _plugins()
    assert plugin.enabled is False
    assert warnings == []
    assert await _handled()


@pytest.mark.parametrize("value", ["", " , "])
async def test_an_empty_value_does_nothing(github, monkeypatch, value):
    monkeypatch.setattr(settings, "default_plugins", value)
    await default_plugins.install_defaults()
    assert github["calls"] == 0
    assert await _plugins() == [] and await _handled() == []


async def test_a_bad_entry_does_not_stop_the_others(github, warnings, monkeypatch):
    monkeypatch.setattr(settings, "default_plugins", f"not a repo, {SOURCE}@v1")
    await default_plugins.install_defaults()
    assert len(warnings) == 1 and "not a repo" in warnings[0]
    assert [p.source for p in await _plugins()] == [f"{SOURCE}@v1"]
    assert await _handled() == [SOURCE]


async def test_the_api_starts_without_waiting_and_cancels_on_shutdown(github, monkeypatch):
    order = []

    async def hang(source):
        order.append("fetching")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            order.append("cancelled")
            raise

    monkeypatch.setattr(plugin_source, "resolve_commit", hang)
    async with asyncio.timeout(10), main.lifespan(main.app):
        order.append("serving")
        while "fetching" not in order:
            await asyncio.sleep(0.01)
    assert order == ["serving", "fetching", "cancelled"]


def test_the_suite_runs_without_default_plugins():
    assert settings.default_plugins == ""
    assert type(settings).model_fields["default_plugins"].default == "martian56/redcell-skills"
