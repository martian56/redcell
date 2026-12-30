"""Plugins API: preview, install, switch, update and remove. GitHub is never called."""

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import pytest
from app import plugin_source
from app.main import app
from app.plugin_source import SourceError, parse_source
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redcell_core import seed
from redcell_core.config import settings
from redcell_core.db import engine, session_scope
from redcell_core.models import Plugin, SkillRecord
from redcell_core.repositories import plugins as plugins_repo
from redcell_core.repositories import skills as skills_repo
from redcell_core.skills import clear_cache
from redcell_core.skills.plugins import read_plugin
from sqlalchemy import delete

BASE = "/api/v1/plugins"
SOURCE = "acme/lab-skills"
C1 = "a" * 40
C2 = "b" * 40


async def _boot():
    await engine.dispose(close=False)
    await seed.bootstrap()
    async with session_scope() as s:
        await s.execute(delete(SkillRecord))
        await s.execute(delete(Plugin))
    await engine.dispose()
    clear_cache()
    plugin_source._commits.clear()


@pytest.fixture(autouse=True)
def _clean():
    asyncio.run(_boot())
    yield
    asyncio.run(_boot())


@pytest.fixture
def client():
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
        yield c


def _skill(name: str, body: str = "Do the thing.") -> str:
    return f"---\nname: {name}\ndescription: About {name}.\n---\n\n{body}\n"


def _zip(skills: dict[str, str], version: str = "1.0.0", name: str = "lab-skills") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("top/.redcell-plugin/plugin.json", json.dumps({"name": name, "version": version}))
        for slug, text in skills.items():
            z.writestr(f"top/skills/{slug}/SKILL.md", text)
            z.writestr(f"top/skills/{slug}/notes.txt", "x")
    return out.getvalue()


V1 = {"graphql": _skill("graphql-notes"), "jwt": _skill("jwt-notes"), "old": _skill("old-notes"),
      "sqli": _skill("sql-injection-testing"), "bad": "no frontmatter"}
V2 = {"graphql": _skill("graphql-notes", "New text."), "jwt": _skill("jwt-notes", "New jwt."),
      "saml": _skill("saml-notes"), "sqli": _skill("sql-injection-testing"), "bad": "no frontmatter"}


@pytest.fixture
def github(monkeypatch):
    state = {"head": C1, "commits": {C1: _zip(V1), C2: _zip(V2, "2.0.0")}, "downloads": []}

    async def resolve(source):
        return state["head"]

    async def download(source, commit):
        state["downloads"].append((str(source), commit))
        return state["commits"][commit]

    monkeypatch.setattr(plugin_source, "resolve_commit", resolve)
    monkeypatch.setattr(plugin_source, "download", download)
    return state


def _install(c, names=("graphql-notes", "jwt-notes", "old-notes")):
    r = c.post(f"{BASE}/install", data={"source": SOURCE, "commit": C1, "skills": json.dumps(list(names))})
    assert r.status_code == 200, r.text
    return r.json()


async def _offered():
    await engine.dispose(close=False)
    async with session_scope() as s:
        names = {k.name for k in await skills_repo.effective(s)}
    await engine.dispose()
    return names


async def _count(model):
    from sqlalchemy import func, select
    await engine.dispose(close=False)
    async with session_scope() as s:
        n = await s.scalar(select(func.count()).select_from(model))
    await engine.dispose()
    return n


def test_plugins_require_auth():
    with TestClient(app) as c:
        assert c.get(BASE).status_code == 401
        assert c.post(f"{BASE}/preview", data={"source": SOURCE}).status_code == 401
        assert c.post(f"{BASE}/install", data={"source": SOURCE, "commit": C1, "skills": "[]"}).status_code == 401
        assert c.get(f"{BASE}/x").status_code == 401
        assert c.patch(f"{BASE}/x", json={"enabled": True}).status_code == 401
        assert c.delete(f"{BASE}/x").status_code == 401
        assert c.post(f"{BASE}/x/update", json={}).status_code == 401


def test_preview_saves_nothing_and_shows_everything(client, github):
    r = client.post(f"{BASE}/preview", data={"source": f"https://github.com/{SOURCE}"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["name"], out["version"], out["source"], out["commit"]) == ("lab-skills", "1.0.0", SOURCE, C1)
    assert out["installedId"] is None
    rows = {k["name"]: k for k in out["skills"]}
    ok = rows["graphql-notes"]
    assert ok["valid"] and not ok["collides"] and ok["reason"] is None and ok["extraFiles"] == 1
    assert "Do the thing." in ok["body"]
    assert rows["sql-injection-testing"]["collides"] and "built-in" in rows["sql-injection-testing"]["reason"]
    assert rows["bad"]["valid"] is False and "frontmatter" in rows["bad"]["reason"]
    assert client.get(BASE).json() == []
    assert asyncio.run(_count(SkillRecord)) == 0


def test_install_starts_off_and_the_switch_offers_the_skills(client, github):
    custom = client.put("/api/v1/skills/jwt-notes", json={"body": _skill("jwt-notes", "Mine.")})
    assert custom.status_code == 200
    out = _install(client, ["graphql-notes", "jwt-notes", "sql-injection-testing", "bad", "nope"])
    assert out["installed"] == ["graphql-notes"]
    reasons = {k["name"]: k["reason"] for k in out["skipped"]}
    assert set(reasons) == {"jwt-notes", "sql-injection-testing", "bad", "nope"}
    assert "custom" in reasons["jwt-notes"] and "not in the plugin" in reasons["nope"]
    assert github["downloads"][-1] == (SOURCE, C1)
    plugin = out["plugin"]
    assert plugin["enabled"] is False and plugin["skillCount"] == 1 and plugin["updatable"] is True
    assert "Mine." in client.get("/api/v1/skills/jwt-notes").json()["body"]
    assert "graphql-notes" not in asyncio.run(_offered())

    row = next(k for k in client.get("/api/v1/skills").json() if k["name"] == "graphql-notes")
    assert (row["source"], row["pluginName"], row["pluginEnabled"], row["enabled"]) == (
        "plugin", "lab-skills", False, False)
    r = client.patch("/api/v1/skills/graphql-notes", json={"enabled": True})
    assert r.status_code == 409 and "lab-skills" in r.json()["detail"]

    assert client.patch(f"{BASE}/{plugin['id']}", json={"enabled": True}).json()["enabled"] is True
    assert "graphql-notes" in asyncio.run(_offered())
    assert client.patch("/api/v1/skills/graphql-notes", json={"enabled": False}).status_code == 200
    assert "graphql-notes" not in asyncio.run(_offered())
    assert client.get(f"{BASE}/{plugin['id']}").json()["skills"][0]["enabled"] is False


def test_install_refuses_duplicates_and_empty_choices(client, github):
    url = f"{BASE}/install"
    assert client.post(url, data={"source": SOURCE, "commit": C1, "skills": "[]"}).status_code == 422
    assert client.post(url, data={"source": SOURCE, "commit": C1, "skills": "oops"}).status_code == 422
    r = client.post(url, data={"source": SOURCE, "commit": C1, "skills": '["bad"]'})
    assert r.status_code == 422 and "None of the chosen skills" in r.json()["detail"]
    assert client.get(BASE).json() == []
    _install(client)
    again = client.post(url, data={"source": SOURCE, "commit": C1, "skills": '["jwt-notes"]'})
    assert again.status_code == 409


def test_remove_deletes_only_the_plugin_skills(client, github):
    client.put("/api/v1/skills/house-notes", json={"body": _skill("house-notes")})
    plugin = _install(client)["plugin"]
    assert client.delete(f"{BASE}/{plugin['id']}").status_code == 204
    names = {k["name"] for k in client.get("/api/v1/skills").json()}
    assert "house-notes" in names and "graphql-notes" not in names
    assert client.get(f"{BASE}/{plugin['id']}").status_code == 404
    assert client.delete(f"{BASE}/{plugin['id']}").status_code == 404


def test_update_shows_then_applies(client, github):
    plugin = _install(client)["plugin"]
    url = f"{BASE}/{plugin['id']}"
    client.patch(url, json={"enabled": True})
    client.patch("/api/v1/skills/graphql-notes", json={"enabled": False})
    github["head"] = C2

    plan = client.post(f"{url}/update", json={"apply": False}).json()
    assert (plan["applied"], plan["currentCommit"], plan["commit"], plan["version"]) == (False, C1, C2, "2.0.0")
    assert [k["name"] for k in plan["added"]] == ["saml-notes"]
    assert {k["name"] for k in plan["changed"]} == {"graphql-notes", "jwt-notes"}
    change = next(k for k in plan["changed"] if k["name"] == "graphql-notes")
    assert "New text." in change["body"] and "Do the thing." in change["currentBody"]
    assert change["enabled"] is False
    assert plan["removed"] == ["old-notes"]
    assert client.get(url).json()["commit"] == C1
    assert "Do the thing." in client.get("/api/v1/skills/graphql-notes").json()["body"]

    assert client.post(f"{url}/update", json={"apply": True}).status_code == 422
    done = client.post(f"{url}/update", json={"apply": True, "commit": C2})
    assert done.status_code == 200, done.text
    after = done.json()["plugin"]
    assert (after["commit"], after["version"], after["enabled"]) == (C2, "2.0.0", True)
    flags = {k["name"]: k["enabled"] for k in after["skills"]}
    assert flags == {"graphql-notes": False, "jwt-notes": True, "saml-notes": False}
    assert "New text." in client.get("/api/v1/skills/graphql-notes").json()["body"]
    again = client.post(f"{url}/update", json={"apply": False}).json()
    assert not (again["added"] or again["changed"] or again["removed"] or again["kept"])


def test_update_keeps_edited_skills_and_says_so(client, github):
    plugin = _install(client)["plugin"]
    for name in ("jwt-notes", "old-notes"):
        assert client.put(f"/api/v1/skills/{quote(name)}", json={"body": _skill(name, "Edited.")}).status_code == 200
    detail = client.get(f"{BASE}/{plugin['id']}").json()
    assert {k["name"] for k in detail["skills"] if k["edited"]} == {"jwt-notes", "old-notes"}
    out = client.post(f"{BASE}/{plugin['id']}/update", json={"apply": True, "commit": C2}).json()
    assert {k["name"] for k in out["kept"]} == {"jwt-notes", "old-notes"}
    assert out["removed"] == []
    for name in ("jwt-notes", "old-notes"):
        assert "Edited." in client.get(f"/api/v1/skills/{name}").json()["body"]


def test_new_skills_start_off_when_the_plugin_is_turned_on_during_the_download(client, github, monkeypatch):
    plugin = _install(client)["plugin"]

    async def download(source, commit):
        async with session_scope() as s:
            await plugins_repo.set_enabled(s, await plugins_repo.get(s, plugin["id"]), True)
        return github["commits"][commit]

    monkeypatch.setattr(plugin_source, "download", download)
    out = client.post(f"{BASE}/{plugin['id']}/update", json={"apply": True, "commit": C2}).json()["plugin"]
    assert out["enabled"] is True
    assert {k["name"]: k["enabled"] for k in out["skills"]}["saml-notes"] is False


def test_update_answers_404_when_the_plugin_is_removed_during_the_download(client, github, monkeypatch):
    plugin = _install(client)["plugin"]

    async def download(source, commit):
        async with session_scope() as s:
            await plugins_repo.delete(s, await plugins_repo.get(s, plugin["id"]))
        return github["commits"][commit]

    monkeypatch.setattr(plugin_source, "download", download)
    r = client.post(f"{BASE}/{plugin['id']}/update", json={"apply": True, "commit": C2})
    assert r.status_code == 404
    assert asyncio.run(_count(SkillRecord)) == 0


async def _edit(name: str) -> None:
    async with session_scope() as s:
        await skills_repo.save_body(s, name, _skill(name, "Edited."))


async def _update_around_edits(plugin_id: str) -> tuple[list[str], bool, str]:
    await engine.dispose(close=False)
    bundle = read_plugin(_zip(V2, "2.0.0"), "lab-skills")
    async with session_scope() as s:
        plugin = await plugins_repo.get(s, plugin_id)
        held = await plugins_repo.skills_of(s, plugin_id)
        await _edit("old-notes")
        plan = await plugins_repo.plan_update(s, plugin, bundle, lock=True)
        late = asyncio.create_task(_edit("jwt-notes"))
        await asyncio.sleep(0.5)
        waited = not late.done()
        await plugins_repo.apply_update(s, plugin, bundle, plan, commit=C2, skills=[])
        assert held
    await late
    async with session_scope() as s:
        body = (await skills_repo.get_row(s, "jwt-notes")).body
    await engine.dispose()
    return [name for name, _ in plan.kept], waited, body


def test_an_edit_saved_while_an_update_is_applied_is_kept(client, github):
    plugin = _install(client)["plugin"]
    kept, waited, body = asyncio.run(_update_around_edits(plugin["id"]))
    assert kept == ["old-notes"]
    assert waited
    assert "Edited." in body
    assert "Edited." in client.get("/api/v1/skills/old-notes").json()["body"]


def test_a_playbook_added_to_the_skills_folder_later_is_not_changed_through_the_plugin(client, github, tmp_path, monkeypatch):
    _install(client)
    assert client.patch("/api/v1/skills/jwt-notes", json={"enabled": False}).status_code == 200
    (tmp_path / "jwt.md").write_text(_skill("jwt-notes", "From the folder."), encoding="utf-8")
    monkeypatch.setattr(settings, "skills_dir", str(tmp_path))
    clear_cache()
    assert "jwt-notes" in asyncio.run(_offered())
    off = client.patch("/api/v1/skills/jwt-notes", json={"enabled": False})
    saved = client.put("/api/v1/skills/jwt-notes", json={"body": _skill("jwt-notes", "Mine.")})
    for r in (off, saved):
        assert r.status_code == 409 and "lab-skills" in r.json()["detail"]


def test_skills_left_out_at_install_are_offered_but_not_added_by_an_update(client, github):
    plugin = _install(client, ["graphql-notes"])["plugin"]
    url = f"{BASE}/{plugin['id']}/update"
    plan = client.post(url, json={"apply": False}).json()
    assert plan["added"] == []
    assert {"jwt-notes", "old-notes"} <= {k["name"] for k in plan["available"]}
    out = client.post(url, json={"apply": True, "commit": C1}).json()
    assert [k["name"] for k in out["plugin"]["skills"]] == ["graphql-notes"]
    out = client.post(url, json={"apply": True, "commit": C1, "skills": ["jwt-notes", "bad"]}).json()
    assert [k["name"] for k in out["plugin"]["skills"]] == ["graphql-notes", "jwt-notes"]
    assert [k["name"] for k in out["skipped"]] == ["bad"]


def test_zip_upload_preview_and_install(client):
    data = _zip(V1, name="offline")
    file = {"file": ("offline.zip", data, "application/zip")}
    out = client.post(f"{BASE}/preview", files=file).json()
    assert (out["name"], out["source"]) == ("offline", "zip:offline.zip")
    assert out["commit"].startswith("sha256:")
    form = {"commit": out["commit"], "skills": '["graphql-notes"]'}
    other = {"file": ("offline.zip", _zip(V2), "application/zip")}
    assert client.post(f"{BASE}/install", data=form, files=other).status_code == 409
    r = client.post(f"{BASE}/install", data=form, files=file)
    assert r.status_code == 200, r.text
    plugin = r.json()["plugin"]
    assert plugin["updatable"] is False
    assert client.post(f"{BASE}/{plugin['id']}/update", json={"apply": False}).status_code == 409


def test_bad_uploads_and_sources(client, github):
    r = client.post(f"{BASE}/preview", files={"file": ("x.zip", b"nope", "application/zip")})
    assert r.status_code == 422 and "zip archive" in r.json()["detail"]
    assert client.post(f"{BASE}/preview").status_code == 422
    r = client.post(f"{BASE}/preview", data={"source": "http://169.254.169.254/latest"})
    assert r.status_code == 422
    assert github["downloads"] == []


@pytest.mark.parametrize(("text", "expected"), [
    ("acme/lab", ("acme", "lab", None)),
    (" acme/lab@v1.2 ", ("acme", "lab", "v1.2")),
    ("https://github.com/acme/lab", ("acme", "lab", None)),
    ("https://www.github.com/acme/lab", ("acme", "lab", None)),
    ("github.com/acme/lab", ("acme", "lab", None)),
    ("www.github.com/acme/lab", ("acme", "lab", None)),
    ("github.com/acme/lab/tree/v1", ("acme", "lab", "v1")),
    ("https://github.com/acme/lab.git", ("acme", "lab", None)),
    ("https://github.com/acme/lab/tree/feature/x/", ("acme", "lab", "feature/x")),
])
def test_parse_source(text, expected):
    s = parse_source(text)
    assert (s.owner, s.repo, s.ref) == expected


@pytest.mark.parametrize("text", [
    "", "acme", "acme/..", "acme/lab/extra", "acme/lab@../../x", "acme/lab@-x", "acme/lab@a b", "acme/lab@",
    "http://github.com/acme/lab", "http://www.github.com/acme/lab", "https://github.com.evil.test/acme/lab", "https://evil.test/acme/lab",
    "https://github.com@evil.test/acme/lab", "https://github.com/acme/lab?x=1", "acme/lab\n@x", "acme/lab@x#y",
    "https://github.com/acme/lab/tree/a//b", "acme/.git",
])
def test_parse_source_refuses(text):
    with pytest.raises(SourceError):
        parse_source(text)


def _transport(monkeypatch, handler):
    seen = []

    def handle(request):
        seen.append(request.url)
        return handler(request)

    monkeypatch.setattr(plugin_source, "_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handle), follow_redirects=False))
    return seen


def _pkt(line: str) -> bytes:
    return f"{len(line) + 4:04x}{line}".encode()


def _refs(*refs: tuple[str, str]) -> bytes:
    lines = [f"{commit} {name}" for commit, name in refs]
    lines[0] += "\0multi_ack agent=git/github"
    return (_pkt("# service=git-upload-pack\n") + b"0000" + b"".join(_pkt(f"{line}\n") for line in lines) + b"0000")


REFS = _refs((C1, "HEAD"), (C2, "refs/heads/feature/x"), (C1, "refs/heads/main"), ("c" * 40, "refs/tags/v1"),
             ("d" * 40, "refs/tags/v1^{}"), ("e" * 40, "refs/tags/v2"), ("f" * 40, "refs/heads/v2-old"))


def _ok(data: bytes) -> httpx.Response:
    return httpx.Response(200, stream=httpx.ByteStream(data))


def _resolve(text: str) -> str:
    return asyncio.run(plugin_source.resolve_commit(parse_source(text)))


def _by_host(git, api=None):
    return lambda r: git() if r.url.host == "github.com" else (api or (lambda: httpx.Response(500)))()


def test_fetch_uses_fixed_hosts(monkeypatch):
    seen = _transport(monkeypatch, lambda r: _ok(REFS))
    source = parse_source("acme/lab@feature/x")
    assert asyncio.run(plugin_source.resolve_commit(source)) == C2
    asyncio.run(plugin_source.download(source, C2))
    assert [u.host for u in seen] == ["github.com", "codeload.github.com"]
    assert seen[0].raw_path == b"/acme/lab.git/info/refs?service=git-upload-pack"
    assert seen[1].path == f"/acme/lab/zip/{C2}"
    with pytest.raises(SourceError):
        asyncio.run(plugin_source.download(source, "main"))
    assert len(seen) == 2


@pytest.mark.parametrize(("text", "commit"), [
    ("acme/lab", C1), ("acme/lab@main", C1), ("acme/lab@feature/x", C2), ("acme/lab@v1", "d" * 40),
    ("acme/lab@v2", "e" * 40), ("acme/lab@tags/v1", "d" * 40), ("acme/lab@heads/main", C1),
])
def test_refs_are_resolved_without_the_api(monkeypatch, text, commit):
    seen = _transport(monkeypatch, _by_host(lambda: _ok(REFS)))
    assert _resolve(text) == commit
    assert [u.host for u in seen] == ["github.com"]


@pytest.mark.parametrize("step", [1, 3, 7, 50])
def test_refs_are_read_from_chunks_of_any_size(step):
    reader = plugin_source.RefReader("v1")
    for at in range(0, len(REFS), step):
        reader.feed(REFS[at:at + step])
    assert reader.finished and reader.commit == "d" * 40


def test_the_ref_list_is_dropped_once_the_wanted_ref_is_known():
    reader = plugin_source.RefReader(None)
    assert reader.feed(REFS[:200]) is True
    assert reader.commit == C1


def test_a_missing_ref_is_not_looked_up_again(monkeypatch):
    seen = _transport(monkeypatch, _by_host(lambda: _ok(REFS)))
    with pytest.raises(SourceError) as err:
        _resolve("acme/lab@nope")
    assert err.value.status == 404 and len(seen) == 1


def test_a_short_commit_goes_to_the_api_and_a_full_one_needs_no_call(monkeypatch):
    seen = _transport(monkeypatch, _by_host(lambda: _ok(REFS), lambda: _ok(C2.encode())))
    assert _resolve("acme/lab@bbbbbbb") == C2
    assert [u.host for u in seen] == ["github.com", "api.github.com"]
    assert seen[1].raw_path == b"/repos/acme/lab/commits/bbbbbbb"
    assert _resolve(f"acme/lab@{C1.upper()}") == C1
    assert len(seen) == 2


@pytest.mark.parametrize("git", [
    lambda: httpx.Response(500),
    lambda: httpx.Response(429),
    lambda: _ok(b"<html>hello</html>"),
    lambda: _ok(b"0003"),
    lambda: _ok(_pkt("# service=git-receive-pack\n")),
    lambda: _ok(_pkt("# service=git-upload-pack\n") + b"0000" + _pkt("nonsense\n") + b"0000"),
    lambda: _ok(REFS[:80]),
])
def test_the_api_is_the_fallback_when_git_cannot_answer(monkeypatch, git):
    seen = _transport(monkeypatch, _by_host(git, lambda: _ok(C2.encode())))
    assert _resolve("acme/lab@v1") == C2
    assert [u.host for u in seen] == ["github.com", "api.github.com"]


def test_a_ref_list_that_is_too_long_falls_back(monkeypatch):
    monkeypatch.setattr(plugin_source, "MAX_REFS_BYTES", 100)
    seen = _transport(monkeypatch, _by_host(lambda: _ok(REFS), lambda: _ok(C2.encode())))
    assert _resolve("acme/lab@v1") == C2
    assert len(seen) == 2


@pytest.mark.parametrize(("response", "status"), [
    (httpx.Response(302, headers={"location": "http://169.254.169.254/"}), 422),
    (httpx.Response(401), 404),
    (httpx.Response(404), 404),
])
def test_a_moved_or_missing_repository_is_final(monkeypatch, response, status):
    seen = _transport(monkeypatch, lambda r: response)
    with pytest.raises(SourceError) as err:
        _resolve("acme/lab")
    assert err.value.status == status
    assert len(seen) == 1


@pytest.mark.parametrize(("api", "status"), [
    (lambda: httpx.Response(302, headers={"location": "http://169.254.169.254/"}), 422),
    (lambda: httpx.Response(404), 404),
    (lambda: httpx.Response(500), 502),
    (lambda: httpx.Response(429), 503),
    (lambda: _ok(b"not a commit"), 502),
    (lambda: _ok(b"x" * (70 * 1024)), 413),
])
def test_fetch_errors(monkeypatch, api, status):
    seen = _transport(monkeypatch, _by_host(lambda: httpx.Response(500), api))
    with pytest.raises(SourceError) as err:
        _resolve("acme/lab")
    assert err.value.status == status
    assert len(seen) == 2
    assert plugin_source._commits == {}


def test_a_resolved_commit_is_kept_for_a_short_time(monkeypatch):
    now = [100.0]
    looked_up = []

    async def look_up(source):
        looked_up.append(str(source))
        return C1

    monkeypatch.setattr(plugin_source, "_look_up", look_up)
    monkeypatch.setattr(plugin_source, "time", SimpleNamespace(monotonic=lambda: now[0]))
    for text in ("acme/lab", "ACME/Lab", "acme/lab@main"):
        assert _resolve(text) == C1
    assert looked_up == ["acme/lab", "acme/lab@main"]
    now[0] += plugin_source.COMMIT_TTL + 1
    assert _resolve("acme/lab") == C1
    assert looked_up == ["acme/lab", "acme/lab@main", "acme/lab"]


def test_only_a_limited_number_of_commits_is_kept(monkeypatch):
    async def look_up(source):
        return C1

    monkeypatch.setattr(plugin_source, "_look_up", look_up)
    monkeypatch.setattr(plugin_source, "MAX_CACHED_COMMITS", 3)
    for n in range(6):
        _resolve(f"acme/lab{n}")
    assert [key[1] for key in plugin_source._commits] == ["lab3", "lab4", "lab5"]


def test_the_token_goes_only_to_the_api(monkeypatch, caplog):
    sent = []

    def handle(request):
        sent.append((request.url.host, request.headers.get("authorization")))
        return httpx.Response(500) if request.url.host == "github.com" else _ok(C1.encode())

    monkeypatch.setattr(plugin_source, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(settings, "github_token", SecretStr("s3cret-token"))
    with caplog.at_level("DEBUG"):
        source = parse_source("acme/lab")
        assert asyncio.run(plugin_source.resolve_commit(source)) == C1
        asyncio.run(plugin_source.download(source, C1))
    assert sent == [("github.com", None), ("api.github.com", "Bearer s3cret-token"), ("codeload.github.com", None)]
    assert "s3cret" not in caplog.text and "s3cret" not in repr(settings)


def _foreign_zip(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for path, text in files.items():
            z.writestr(f"top/{path}", text)
    return out.getvalue()


def _market(version: str = "1.0.0", **extra: str) -> bytes:
    return _foreign_zip({
        ".claude-plugin/marketplace.json": json.dumps({"name": "lab-market", "plugins": [
            {"name": "web-kit", "source": "./plugins/web", "description": "Web notes."},
            {"name": "net-kit", "source": "./plugins/net"},
            {"name": "far-kit", "source": {"source": "github", "repo": "other/far", "ref": "v2"}},
        ]}),
        "plugins/web/.claude-plugin/plugin.json": json.dumps({"name": "web-kit", "version": version}),
        "plugins/web/skills/graphql/SKILL.md": _skill("graphql-notes"),
        "plugins/web/commands/triage.md": "---\ndescription: Sort the findings.\n---\nRank each finding.\n",
        "plugins/web/hooks/hooks.json": "{}",
        "plugins/net/skills/smb/SKILL.md": _skill("smb-notes"),
        **extra,
    })


def test_a_marketplace_is_listed_and_each_plugin_installs_on_its_own(client, github):
    github["commits"] = {C1: _market(), C2: _market("2.0.0", **{"plugins/web/skills/new/SKILL.md": _skill("new-notes")})}
    listed = client.post(f"{BASE}/preview", data={"source": SOURCE}).json()
    assert (listed["name"], listed["format"], listed["entry"]) == ("lab-market", "Claude Code marketplace", "")
    assert listed["skills"] == [] and listed["installedId"] is None
    assert [(e["name"], e["source"]) for e in listed["entries"]] == [
        ("web-kit", ""), ("net-kit", ""), ("far-kit", "other/far@v2")]
    assert {source for source, _ in github["downloads"]} == {SOURCE}
    refused = client.post(f"{BASE}/install", data={"source": SOURCE, "commit": C1, "skills": '["graphql-notes"]'})
    assert refused.status_code == 422 and "Choose one" in refused.json()["detail"]

    one = client.post(f"{BASE}/preview", data={"source": SOURCE, "plugin": "web-kit"}).json()
    assert (one["name"], one["format"], one["entry"]) == ("web-kit", "Claude Code plugin", "web-kit")
    assert [(k["name"], k["kind"]) for k in one["skills"]] == [("graphql-notes", "skill"), ("triage", "command")]
    assert one["leftOut"] == [{"kind": "hooks", "count": 1}]

    for name, skill in (("web-kit", "graphql-notes"), ("net-kit", "smb-notes")):
        r = client.post(f"{BASE}/install", data={"source": SOURCE, "commit": C1, "plugin": name,
                                                 "skills": json.dumps([skill])})
        assert r.status_code == 200, r.text
    plugins = {p["name"]: p for p in client.get(BASE).json()}
    assert {name: (p["source"], p["entry"]) for name, p in plugins.items()} == {
        "web-kit": (SOURCE, "web-kit"), "net-kit": (SOURCE, "net-kit")}

    github["head"] = C2
    plan = client.post(f"{BASE}/{plugins['web-kit']['id']}/update", json={"apply": False}).json()
    assert plan["version"] == "2.0.0"
    assert [k["name"] for k in plan["added"]] == ["new-notes"]
    assert [k["name"] for k in plan["available"]] == ["triage"]
    assert plan["removed"] == []


def test_an_unknown_or_outside_plugin_of_a_marketplace_is_refused(client, github):
    github["commits"] = {C1: _market()}
    for name, words in (("nope", "does not list"), ("far-kit", "other/far@v2"), ("./plugins/none", "no such folder")):
        r = client.post(f"{BASE}/preview", data={"source": SOURCE, "plugin": name})
        assert r.status_code == 422 and words in r.json()["detail"], r.text
    assert client.post(f"{BASE}/preview", data={"source": SOURCE, "plugin": "x" * 501}).status_code == 422


def test_an_update_stops_when_a_repository_starts_to_list_several_plugins(client, github):
    plugin = _install(client)["plugin"]
    github["commits"][C2] = _market()
    r = client.post(f"{BASE}/{plugin['id']}/update", json={"apply": True, "commit": C2})
    assert r.status_code == 409 and "several plugins" in r.json()["detail"]


def test_a_long_playbook_can_be_installed_and_edited(client, github):
    text = _skill("long-notes", "word " * 60_000)
    github["commits"] = {C1: _zip({"long": text})}
    out = _install(client, ["long-notes"])
    assert out["installed"] == ["long-notes"]
    saved = client.put("/api/v1/skills/long-notes", json={"body": text + "\nOne more line.\n"})
    assert saved.status_code == 200, saved.text
