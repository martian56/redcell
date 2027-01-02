import asyncio
import datetime as dt
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from app import kali as kali_mod
from app import releases as rel
from app import updater
from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import Notification, SystemUpdate
from redcell_core.repositories import ids
from redcell_core.repositories import settings as settings_repo
from redcell_core.repositories import system_updates as updates_repo
from redcell_core.schemas import User
from redcell_core.security import current_user
from sqlalchemy import delete, select

NOTES = """Container images on GHCR:

| App | Image | Version |
| --- | --- | --- |
| API | `ghcr.io/martian56/redcell-api` | 0.20.0 |
| Kali | `ghcr.io/martian56/redcell-kali` | 1.4.0 |
| Mobile | `ghcr.io/martian56/redcell-mobile` | 1.2.0 |

## What's Changed
* feat: updates page
"""


ALIVE: dict = {"value": None}


class FakeResponse:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}

    def json(self):
        return self._data


class FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _release(tag, *, body="", prerelease=False, draft=False):
    return {"tag_name": tag, "name": tag, "published_at": "2026-12-20T10:00:00Z", "body": body,
            "html_url": f"https://github.com/martian56/redcell/releases/tag/{tag}",
            "prerelease": prerelease, "draft": draft}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    rel.reset()
    ALIVE["value"] = None

    async def fake_running(update_id):
        return ALIVE["value"]

    monkeypatch.setattr(updater, "updater_running", fake_running)
    monkeypatch.setenv("REDCELL_UPDATE_STATE_DIR", str(tmp_path / "updates"))
    monkeypatch.setattr(rel, "_client", lambda: FakeClient())
    yield
    rel.reset()


def _serve(monkeypatch, responses):
    calls = []

    async def fake_get(client, url, headers):
        calls.append((url, dict(headers)))
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(rel, "_get", fake_get)
    return calls


def test_refresh_parses_sorts_and_skips_prereleases(monkeypatch):
    _serve(monkeypatch, [FakeResponse(200, [
        _release("v0.19.2"), _release("v0.20.0", body=NOTES), _release("v0.21.0-rc1", prerelease=True),
        _release("v0.9.0"), _release("v0.22.0", draft=True),
    ], {"etag": '"abc"'})])
    c = asyncio.run(rel.refresh())
    assert [r.tag for r in c.releases] == ["v0.20.0", "v0.19.2", "v0.9.0"]
    assert c.releases[0].kali_version == "1.4.0" and c.releases[0].mobile_version == "1.2.0"
    assert c.releases[1].kali_version is None and c.releases[1].mobile_version is None
    assert c.error is None and c.checked_at


def test_image_versions_from_notes_accepts_a_v_prefix():
    for shown in ("1.3.0", "v1.3.0", "V1.3.0"):
        notes = f"| Kali | `ghcr.io/x/kali` | {shown} |\n| Mobile | `ghcr.io/x/mobile` | {shown} |\n"
        assert rel.image_versions_from_notes(notes) == {"kali": "1.3.0", "mobile": "1.3.0"}


def test_refresh_is_cached_and_check_now_sends_etag(monkeypatch):
    calls = _serve(monkeypatch, [FakeResponse(200, [_release("v0.20.0")], {"etag": '"abc"'}),
                                 FakeResponse(304)])
    asyncio.run(rel.refresh())
    asyncio.run(rel.refresh())
    assert len(calls) == 1
    c = asyncio.run(rel.refresh(force=True))
    assert len(calls) == 2
    assert calls[1][1]["if-none-match"] == '"abc"'
    assert [r.tag for r in c.releases] == ["v0.20.0"]
    assert all("cookie" not in h and "authorization" not in h for _, h in calls)


def test_refresh_reports_rate_limit_and_waits(monkeypatch):
    reset_at = str(int(time.time()) + 600)
    calls = _serve(monkeypatch, [FakeResponse(403, {}, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset_at})])
    c = asyncio.run(rel.refresh())
    assert "rate limit" in c.error
    c = asyncio.run(rel.refresh(force=True))
    assert len(calls) == 1 and "rate limit" in c.error


@pytest.mark.parametrize("status,headers,expected", [
    (200, {}, None),
    (403, {}, None),
    (429, {"retry-after": "30", "x-ratelimit-reset": "5000"}, 1030.0),
    (429, {}, 1060.0),
    (429, {"retry-after": "soon"}, 1060.0),
])
def test_rate_limit_reset(monkeypatch, status, headers, expected):
    monkeypatch.setattr(rel.time, "time", lambda: 1000.0)
    assert rel._rate_limit_reset(FakeResponse(status, {}, headers)) == expected


def test_refresh_offline_keeps_old_releases(monkeypatch):
    _serve(monkeypatch, [FakeResponse(200, [_release("v0.20.0")]), OSError("no route")])
    asyncio.run(rel.refresh())
    c = asyncio.run(rel.refresh(force=True))
    assert "Could not reach GitHub" in c.error
    assert [r.tag for r in c.releases] == ["v0.20.0"]


def test_migrations_between(monkeypatch):
    _serve(monkeypatch, [
        FakeResponse(200, {"files": [
            {"filename": "packages/core/redcell_core/alembic/versions/z0_x.py", "status": "added"},
            {"filename": "apps/web/src/App.tsx", "status": "modified"}]}),
        FakeResponse(200, {"files": [{"filename": "README.md", "status": "modified"}]}),
        FakeResponse(200, {"files": [{"filename": f"f{i}", "status": "modified"} for i in range(300)]}),
    ])
    assert asyncio.run(rel.migrations_between("0.19.2", "v0.20.0")) == {"known": True, "count": 1, "reason": ""}
    assert asyncio.run(rel.migrations_between("0.19.2", "v0.19.3"))["count"] == 0
    assert asyncio.run(rel.migrations_between("0.10.0", "v0.20.0"))["known"] is False
    assert asyncio.run(rel.migrations_between("dev", "v0.20.0"))["known"] is False


def test_migrations_unknown_when_compare_is_unreadable(monkeypatch):
    class Broken(FakeResponse):
        def json(self):
            raise ValueError("bad json")

    _serve(monkeypatch, [Broken(200)])
    assert asyncio.run(rel.migrations_between("0.19.2", "v0.20.0"))["known"] is False


def test_manual_command_quotes_the_compose_dir(monkeypatch):
    monkeypatch.setenv("REDCELL_COMPOSE_DIR", "/srv/red cell")
    assert updater.manual_command().startswith("cd '/srv/red cell'\n")
    monkeypatch.delenv("REDCELL_COMPOSE_DIR")
    assert updater.manual_command().startswith("cd ~/redcell\n")


def test_build_steps_from_marks():
    steps = updater.build_steps([("t1", "pull", "start"), ("t2", "pull", "ok"), ("t3", "migrate", "start")])
    assert [(s["key"], s["state"]) for s in steps] == [("pull", "done"), ("migrate", "active"), ("restart", "pending")]


def test_build_steps_starts_with_the_file_refresh():
    steps = updater.build_steps([])
    assert [s["key"] for s in steps] == ["files", "pull", "migrate", "restart"]
    assert {s["state"] for s in steps} == {"pending"}


def test_build_steps_reports_a_skipped_step():
    steps = updater.build_steps([("t1", "files", "start"), ("t2", "files", "skip"), ("t3", "pull", "start")])
    assert [(s["key"], s["state"]) for s in steps] == [
        ("files", "skipped"), ("pull", "active"), ("migrate", "pending"), ("restart", "pending")]
    assert steps[0]["startedAt"] == "t1" and steps[0]["finishedAt"] == "t2"


@pytest.mark.parametrize("update_id", ["upd-0123abcd", ids.new_id("upd")], ids=["old id", "new id"])
def test_launch_runs_updater_with_state_volume(monkeypatch, update_id):
    monkeypatch.setenv("REDCELL_COMPOSE_DIR", "/srv/redcell")
    monkeypatch.setenv("HOSTNAME", "abc123")
    seen = []

    async def fake_exec(*cmd, timeout=60.0):
        seen.append(cmd)
        if cmd[:2] == ("docker", "inspect"):
            return 0, '[{"Destination": "/var/lib/redcell", "Name": "redcell_redcell_data", "Type": "volume"}]'
        return 0, "container-id"

    monkeypatch.setattr(updater, "_exec", fake_exec)
    assert asyncio.run(updater.launch(update_id)) is True
    run = seen[-1]
    assert run[:4] == ("docker", "run", "-d", "--rm")
    assert "redcell_redcell_data:/state" in run and "/srv/redcell:/srv/redcell" in run
    assert run[run.index("-w") + 1] == "/srv/redcell"
    assert f"RC_UPDATE_ID={update_id}" in run and "RC_COMPOSE_DIR=/srv/redcell" in run
    with pytest.raises(ValueError):
        asyncio.run(updater.launch("upd-x; rm -rf /"))


@pytest.mark.parametrize("path", ["redcell", "./redcell", "~/redcell", "/", ""])
def test_launch_refuses_a_compose_dir_that_is_not_absolute(monkeypatch, path):
    monkeypatch.setenv("REDCELL_COMPOSE_DIR", path)
    seen = []

    async def fake_exec(*cmd, timeout=60.0):
        seen.append(cmd)
        return 0, ""

    monkeypatch.setattr(updater, "_exec", fake_exec)
    with pytest.raises(ValueError, match="absolute path"):
        asyncio.run(updater.launch("upd-0123abcd"))
    assert seen == []


def test_updater_script_covers_every_service():
    lines = updater.SCRIPT.splitlines()
    steps = [line for line in lines if line.startswith(("soft_step ", "step "))]
    assert steps == [
        "soft_step files refresh_files",
        "step pull docker compose pull",
        "step migrate docker compose run --rm -T migrate",
        "step restart restart_all",
    ]
    assert "  docker compose up -d || return 1" in lines
    assert any("--force-recreate --no-deps caddy" in line for line in lines)


FAKE_DOCKER = """#!/bin/sh
case "$1 $2" in
  "compose ps") echo worker-id ;;
  "inspect --format") echo "$WORKER_FILES" ;;
  *) echo "${COMPOSE_FILE-unset}" >> "$CALLS" ;;
esac
"""


@pytest.mark.parametrize(("worker_files", "env_file", "expected"), [
    ("/srv/redcell/docker-compose.yml,/srv/redcell/docker-compose.catch.yml", None,
     "docker-compose.yml:docker-compose.catch.yml"),
    ("/repo/docker-compose.yml,/repo/docker-compose.catch.yml", "SITE_ADDRESS=:80\n",
     "docker-compose.yml:docker-compose.catch.yml"),
    ("/srv/redcell/docker-compose.yml", None, "unset"),
    ("/srv/redcell/docker-compose.yml,/etc/redcell/extra.yml", None, "unset"),
    ("/srv/redcell/docker-compose.yml,/srv/redcell/removed.yml", None, "unset"),
    ("", None, "unset"),
    ("/srv/redcell/docker-compose.yml,/srv/redcell/docker-compose.catch.yml",
     "COMPOSE_FILE=docker-compose.yml\n", "unset"),
    ("/srv/redcell/docker-compose.yml,/srv/redcell/docker-compose.catch.yml",
     "export COMPOSE_FILE=docker-compose.yml\n", "unset"),
])
def test_updater_script_keeps_the_worker_compose_files(tmp_path, worker_files, env_file, expected):
    checkout, bin_dir, calls = tmp_path / "checkout", tmp_path / "bin", tmp_path / "calls"
    checkout.mkdir()
    bin_dir.mkdir()
    for name in ("docker-compose.yml", "docker-compose.catch.yml"):
        (checkout / name).touch()
    if env_file:
        (checkout / ".env").write_text(env_file)
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "RC_STATE": str(tmp_path / "state"), "RC_UPDATE_ID": "upd-0123abcd",
           "RC_COMPOSE_DIR": "/srv/redcell", "WORKER_FILES": worker_files, "CALLS": str(calls)}
    subprocess.run(["sh", "-c", updater.SCRIPT], cwd=checkout, env=env, check=True)
    assert calls.read_text().splitlines() == [expected] * 3
    assert (tmp_path / "state/upd-0123abcd/steps").read_text().endswith("done ok\n")


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.mark.parametrize(("case", "mark", "content"), [
    ("clean", "ok", "new"),
    ("unrelated change", "ok", "new"),
    ("conflicting change", "skip", "mine"),
    ("no remote", "skip", "old"),
    ("not a checkout", "skip", "old"),
])
def test_updater_script_refreshes_the_checkout(tmp_path, case, mark, content):
    origin, checkout, bin_dir = tmp_path / "origin", tmp_path / "checkout", tmp_path / "bin"
    origin.mkdir()
    bin_dir.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    (origin / "docker-compose.yml").write_text("old")
    (origin / "README.md").write_text("readme")
    _git(origin, "add", ".")
    _git(origin, "commit", "-q", "-m", "old")
    _git(tmp_path, "clone", "-q", "origin", "checkout")
    (origin / "docker-compose.yml").write_text("new")
    _git(origin, "commit", "-q", "-am", "new")
    if case == "unrelated change":
        (checkout / "README.md").write_text("edited")
    elif case == "conflicting change":
        (checkout / "docker-compose.yml").write_text("mine")
    elif case == "no remote":
        _git(checkout, "remote", "set-url", "origin", str(tmp_path / "gone"))
    elif case == "not a checkout":
        (checkout / ".git").rename(tmp_path / "moved-git")
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    git_dir = str(Path(shutil.which("git")).parent)
    env = {"PATH": os.pathsep.join([str(bin_dir), git_dir, "/usr/bin", "/bin"]),
           "RC_STATE": str(tmp_path / "state"), "RC_UPDATE_ID": "upd-0123abcd",
           "RC_COMPOSE_DIR": str(checkout), "WORKER_FILES": "", "CALLS": str(tmp_path / "calls")}
    subprocess.run(["sh", "-c", updater.SCRIPT], cwd=checkout, env=env, check=True)
    marks = [line.split()[1:] for line in (tmp_path / "state/upd-0123abcd/steps").read_text().splitlines()]
    assert marks[:2] == [["files", "start"], ["files", mark]]
    assert marks[-1] == ["done", "ok"]
    assert (checkout / "docker-compose.yml").read_text() == content
    assert (tmp_path / "state/upd-0123abcd/files.log").read_text().strip()


def _write_marks(update_id, lines, logs=None):
    d = updater.state_dir() / update_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "steps").write_text("".join(f"{a} {b} {c}\n" for a, b, c in lines))
    for k, v in (logs or {}).items():
        (d / f"{k}.log").write_text(v)


async def _new_update(from_v="0.19.2", to_v="0.20.0") -> str:
    async with session_scope() as s:
        await s.execute(delete(SystemUpdate))
        row = await updates_repo.create(s, from_version=from_v, to_version=to_v, started_by="admin")
        uid = row.id
    await engine.dispose()
    return uid


async def _reconcile(current, now=None):
    async with session_scope() as s:
        await updater.reconcile(s, current, now=now)
    async with session_scope() as s:
        row = (await s.scalars(select(SystemUpdate))).one()
        out = (row.status, row.error, row.steps)
    await engine.dispose()
    return out


def test_reconcile_failure_keeps_error_text():
    uid = asyncio.run(_new_update())
    _write_marks(uid, [("2026-12-21T10:00:00Z", "pull", "start"), ("2026-12-21T10:01:00Z", "pull", "fail")],
                 {"pull": "Error response from daemon: manifest unknown"})
    status, error, steps = asyncio.run(_reconcile("0.19.2"))
    assert status == "failed"
    assert "Download the new images failed" in error and "manifest unknown" in error
    assert steps[0]["state"] == "failed"


def test_reconcile_success_after_restart():
    uid = asyncio.run(_new_update())
    _write_marks(uid, [("t", "pull", "start"), ("t", "pull", "ok"), ("t", "migrate", "start"), ("t", "migrate", "ok"),
                       ("t", "restart", "start"), ("t", "restart", "ok"), ("t", "done", "ok")])
    status, error, steps = asyncio.run(_reconcile("0.20.0"))
    assert status == "succeeded" and error is None
    assert all(s["state"] == "done" for s in steps)


def test_reconcile_success_with_skipped_files():
    uid = asyncio.run(_new_update())
    _write_marks(uid, [("t", "files", "start"), ("t", "files", "skip"), ("t", "pull", "ok"), ("t", "migrate", "ok"),
                       ("t", "restart", "ok"), ("t", "done", "ok")])
    status, error, steps = asyncio.run(_reconcile("0.20.0"))
    assert status == "succeeded" and error is None
    assert [s["state"] for s in steps] == ["skipped", "done", "done", "done"]


def test_reconcile_done_but_old_version_fails():
    uid = asyncio.run(_new_update())
    _write_marks(uid, [("t", "pull", "ok"), ("t", "migrate", "ok"), ("t", "restart", "ok"), ("t", "done", "ok")])
    status, error, _ = asyncio.run(_reconcile("0.19.2"))
    assert status == "failed" and "still on 0.19.2" in error


def test_reconcile_without_marks_is_not_called_a_success():
    asyncio.run(_new_update())
    ALIVE["value"] = False
    status, error, _ = asyncio.run(_reconcile("0.20.0"))
    assert status == "unconfirmed" and "could not be confirmed" in error


def test_reconcile_without_marks_waits_while_updater_runs():
    asyncio.run(_new_update())
    ALIVE["value"] = True
    status, _, _ = asyncio.run(_reconcile("0.20.0"))
    assert status == "running"


def test_reconcile_without_marks_notices_a_stopped_updater():
    asyncio.run(_new_update())
    ALIVE["value"] = False
    later = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5)
    status, error, _ = asyncio.run(_reconcile("0.19.2", now=later))
    assert status == "failed" and "stopped before it finished" in error


def test_reconcile_long_step_stays_running_while_updater_lives():
    uid = asyncio.run(_new_update())
    _write_marks(uid, [("2026-01-01T00:00:00Z", "pull", "start")])
    ALIVE["value"] = True
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)
    status, _, _ = asyncio.run(_reconcile("0.19.2", now=later))
    assert status == "running"


def test_reconcile_stalled_update_fails_when_docker_cannot_tell():
    asyncio.run(_new_update())
    ALIVE["value"] = None
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)
    status, error, _ = asyncio.run(_reconcile("0.19.2", now=later))
    assert status == "failed" and "stopped reporting progress" in error


def test_reconcile_in_progress_stays_running():
    uid = asyncio.run(_new_update())
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    _write_marks(uid, [(now, "pull", "start")])
    status, _, steps = asyncio.run(_reconcile("0.19.2"))
    assert status == "running" and steps[0]["state"] == "active"


def test_kali_version_detection(monkeypatch):
    assert kali_mod.split_image("ghcr.io/martian56/redcell-kali:1.3.0") == ("ghcr.io/martian56/redcell-kali", "1.3.0", None)
    assert kali_mod.split_image("localhost:5000/kali") == ("localhost:5000/kali", None, None)
    assert kali_mod.split_image("ghcr.io/x/kali@sha256:ab") == ("ghcr.io/x/kali", None, "sha256:ab")
    assert kali_mod.split_image("ghcr.io/x/kali:1.3.0@sha256:ab") == ("ghcr.io/x/kali", "1.3.0", "sha256:ab")
    repo = "ghcr.io/martian56/redcell-kali"
    assert kali_mod.version_from_inspect(kali_mod.KALI, repo, {"Config": {"Labels": {kali_mod.KALI.label: "1.3.0"}}}) == "1.3.0"
    assert kali_mod.version_from_inspect(kali_mod.KALI, repo, {"RepoTags": [f"{repo}:latest", f"{repo}:1.2.0", f"{repo}:1.3.0"]}) == "1.3.0"
    assert kali_mod.version_from_inspect(kali_mod.KALI, repo, {"RepoTags": [f"{repo}:latest"]}) is None

    monkeypatch.setenv("REDCELL_KALI_VERSION", "1.3.0")

    async def inspect_old(image):
        return {"RepoTags": [f"{repo}:latest", f"{repo}:1.2.0"]}

    monkeypatch.setattr(kali_mod, "inspect_image", inspect_old)
    out = asyncio.run(kali_mod.image_status(kali_mod.KALI, f"{repo}:latest", "1.4.0"))
    assert out["in_use"] == "1.2.0" and out["expected"] == "1.3.0" and out["differs"] is True
    assert out["latest_release_expects"] == "1.4.0"
    assert out["pull_command"] == f"docker pull {repo}:latest"

    async def inspect_missing(image):
        return {}

    monkeypatch.setattr(kali_mod, "inspect_image", inspect_missing)
    out = asyncio.run(kali_mod.image_status(kali_mod.KALI, f"{repo}:latest", None))
    assert out["in_use"] is None and out["differs"] is None and "not on this host" in out["detail"]

    pinned = asyncio.run(kali_mod.image_status(kali_mod.KALI, f"{repo}:1.1.0", None))
    assert pinned["differs"] is True and pinned["pull_command"] is None and "Settings" in pinned["detail"]

    async def inspect_digest(image):
        return {"Config": {"Labels": {kali_mod.KALI.label: "1.2.0"}}}

    monkeypatch.setattr(kali_mod, "inspect_image", inspect_digest)
    by_digest = asyncio.run(kali_mod.image_status(kali_mod.KALI, f"{repo}@sha256:ab", None))
    assert by_digest["in_use"] == "1.2.0" and by_digest["pull_command"] is None and "sha256:ab" in by_digest["detail"]

    tag_and_digest = asyncio.run(kali_mod.image_status(kali_mod.KALI, f"{repo}:1.3.0@sha256:ab", None))
    assert tag_and_digest["in_use"] == "1.2.0" and tag_and_digest["differs"] is True
    assert "pin the Kali image to sha256:ab" in tag_and_digest["detail"]


def test_mobile_version_is_not_the_one_of_its_kali_base(monkeypatch):
    repo = "ghcr.io/martian56/redcell-mobile"
    monkeypatch.setenv("REDCELL_KALI_VERSION", "1.3.0")
    monkeypatch.setenv("REDCELL_MOBILE_VERSION", "1.2.0")
    labels = {kali_mod.KALI.label: "1.3.0"}

    async def inspect(image):
        return {"Config": {"Labels": labels}, "RepoTags": [f"{repo}:latest"]}

    monkeypatch.setattr(kali_mod, "inspect_image", inspect)
    unlabelled = asyncio.run(kali_mod.image_status(kali_mod.MOBILE, f"{repo}:latest", None))
    assert unlabelled["in_use"] is None and unlabelled["differs"] is None and unlabelled["expected"] == "1.2.0"
    assert f"docker pull {repo}:latest" in unlabelled["detail"]

    labels[kali_mod.MOBILE.label] = "1.2.0"
    current = asyncio.run(kali_mod.image_status(kali_mod.MOBILE, f"{repo}:latest", "1.3.0"))
    assert current["in_use"] == "1.2.0" and current["differs"] is False
    assert current["latest_release_expects"] == "1.3.0" and current["detail"] == ""

    pinned = asyncio.run(kali_mod.image_status(kali_mod.MOBILE, f"{repo}:1.1.0", None))
    assert pinned["differs"] is True and "pin the mobile image to 1.1.0" in pinned["detail"]


def test_expected_image_versions_read_the_repo_files(monkeypatch):
    for kind in (kali_mod.KALI, kali_mod.MOBILE):
        monkeypatch.delenv(kind.env, raising=False)
        assert kali_mod.expected_version(kind)


async def _boot(updates_pref=True):
    await seed.bootstrap()
    async with session_scope() as s:
        await s.execute(delete(Notification))
        await s.execute(delete(SystemUpdate))
        cfg = await settings_repo.get(s)
        cfg.notifications = {**(cfg.notifications or {}), "updates": updates_pref}
    await engine.dispose()


async def _notifications():
    await engine.dispose()
    async with session_scope() as s:
        rows = list((await s.scalars(select(Notification).where(Notification.kind == "update_available"))).all())
    await engine.dispose()
    return rows


def _login(c):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


def _stub_github(monkeypatch, latest="v0.20.0"):
    async def fake_get(client, url, headers):
        if "/compare/" in url:
            return FakeResponse(200, {"files": [
                {"filename": "packages/core/redcell_core/alembic/versions/z0_x.py", "status": "added"}]})
        return FakeResponse(200, [_release(latest, body=NOTES), _release("v0.19.2", body="* fix")])

    monkeypatch.setattr(rel, "_get", fake_get)


@pytest.mark.parametrize(("image", "expected"), [("kali", "1.4.0"), ("mobile", "1.2.0")])
def test_image_status_loads_the_releases_when_none_are_cached(monkeypatch, image, expected):
    _stub_github(monkeypatch)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        rel.reset()
        assert c.get(f"/api/v1/system/{image}").json()["latestReleaseExpects"] == expected


def test_release_notification_once_per_version(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    _stub_github(monkeypatch)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.get("/api/v1/system/releases").json()
        assert r["latest"] == "v0.20.0" and r["updateAvailable"] is True
        assert r["releases"][0]["kaliVersion"] == "1.4.0" and r["releases"][0]["mobileVersion"] == "1.2.0"
        mobile = c.get("/api/v1/system/mobile").json()
        assert "redcell-mobile" in mobile["image"] and mobile["latestReleaseExpects"] == "1.2.0"
        c.post("/api/v1/system/releases/check")
        c.get("/api/v1/system/version")
    rows = asyncio.run(_notifications())
    assert len(rows) == 1 and rows[0].title == "REDCELL 0.20.0 is available" and rows[0].link == "updates"


def test_release_notification_is_created_once_under_concurrency(monkeypatch):
    from app.routers import system as system_router

    asyncio.run(_boot())
    cache = rel.ReleaseCache(releases=rel._parse([_release("v0.21.0")]), fetched=True)

    async def one():
        async with session_scope() as s:
            await system_router._notify_new_release(s, "0.19.2", cache)

    async def race():
        await asyncio.gather(*(one() for _ in range(5)))
        await engine.dispose()

    asyncio.run(race())
    rows = asyncio.run(_notifications())
    assert [r.title for r in rows] == ["REDCELL 0.21.0 is available"]


def test_release_notification_respects_setting(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    _stub_github(monkeypatch)
    asyncio.run(_boot(updates_pref=False))
    with TestClient(app) as c:
        _login(c)
        c.get("/api/v1/system/version")
    assert asyncio.run(_notifications()) == []


def test_checks_without_updater_show_manual_command(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    monkeypatch.delenv("REDCELL_COMPOSE_DIR", raising=False)
    _stub_github(monkeypatch)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.get("/api/v1/system/update/checks").json()
        assert r["canUpdate"] is False and r["selfUpdate"] is False and "REDCELL_COMPOSE_DIR" in r["reason"]
        assert "docker compose pull" in r["manualCommand"]
        keys = {ch["key"]: ch for ch in r["checks"]}
        assert keys["runs"]["level"] in ("ok", "warn")
        assert keys["migration"]["level"] == "warn"
        assert keys["disk"]["level"] in ("ok", "warn", "unknown")
        caps = c.get("/api/v1/system/capabilities").json()
        assert caps["features"]["self_update"]["available"] is False


async def _add_run(status: str) -> str:
    from redcell_core.models import Run

    rid = f"run-chk{status[:4]}"
    async with session_scope() as s:
        await s.execute(delete(Run).where(Run.id == rid))
        s.add(Run(id=rid, session_id="ses-updchk", name="check", status=status,
                  started_at=dt.datetime.now(dt.UTC).isoformat(), model="m"))
    await engine.dispose()
    return rid


async def _drop_run(rid: str) -> None:
    from redcell_core.models import Run

    await engine.dispose()
    async with session_scope() as s:
        await s.execute(delete(Run).where(Run.id == rid))
    await engine.dispose()


@pytest.mark.parametrize("status", ["queued", "running", "paused"])
def test_checks_warn_about_a_run_in_progress(monkeypatch, status):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    _stub_github(monkeypatch)
    asyncio.run(_boot())
    rid = asyncio.run(_add_run(status))
    try:
        with TestClient(app) as c:
            _login(c)
            runs = {ch["key"]: ch for ch in c.get("/api/v1/system/update/checks").json()["checks"]}["runs"]
        assert runs["level"] == "warn" and "in progress" in runs["title"]
    finally:
        asyncio.run(_drop_run(rid))


def test_update_flow_records_history(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    monkeypatch.setenv("REDCELL_COMPOSE_DIR", "/srv/redcell")
    _stub_github(monkeypatch)
    launched = []

    async def fake_launch(update_id):
        launched.append(update_id)
        return True

    monkeypatch.setattr(updater, "launch", fake_launch)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/system/update")
        assert r.status_code == 200
        uid = r.json()["id"]
        assert launched == [uid]
        again = c.post("/api/v1/system/update")
        assert (again.status_code, again.json()["detail"]) == (409, "An update is already in progress.")
        st = c.get("/api/v1/system/update/status").json()
        assert st["update"]["status"] == "running" and st["update"]["toVersion"] == "0.20.0"
        _write_marks(uid, [("t", "pull", "ok"), ("t", "migrate", "start"), ("t", "migrate", "fail")],
                     {"migrate": "alembic.util.exc.CommandError: Can't locate revision"})
        st = c.get("/api/v1/system/update/status").json()
        assert st["update"]["status"] == "failed" and "Can't locate revision" in st["update"]["error"]
        hist = c.get("/api/v1/system/update/history").json()
        assert hist[0]["id"] == uid and hist[0]["startedBy"] == "admin" and hist[0]["fromVersion"] == "0.19.2"


def test_update_launch_failure_is_recorded(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    monkeypatch.setenv("REDCELL_COMPOSE_DIR", "/srv/redcell")
    _stub_github(monkeypatch)

    async def broken_launch(update_id):
        raise RuntimeError("Cannot connect to the Docker daemon")

    monkeypatch.setattr(updater, "launch", broken_launch)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        assert c.post("/api/v1/system/update").status_code == 500
        hist = c.get("/api/v1/system/update/history").json()
        assert hist[0]["status"] == "failed" and "Docker daemon" in hist[0]["error"]


def test_a_refused_update_says_why_in_a_sentence(monkeypatch):
    monkeypatch.setenv("REDCELL_VERSION", "0.19.2")
    monkeypatch.delenv("REDCELL_COMPOSE_DIR", raising=False)
    _stub_github(monkeypatch)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.post("/api/v1/system/update")
        assert (r.status_code, r.json()["detail"]) == (
            400, "Updating from the app is not set up on this server. Use the command on the Updates page instead.")
        monkeypatch.setitem(app.dependency_overrides, current_user,
                            lambda: User(id="usr-viewer", username="viewer", role="viewer"))
        r = c.post("/api/v1/system/update")
        assert (r.status_code, r.json()["detail"]) == (403, "Only an admin can start an update.")
