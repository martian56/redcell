"""The release waits for green CI and never moves :latest backwards."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[3]
_BASH = shutil.which("bash")
_APPS = ("api", "worker", "web", "kali", "mobile")

needs_shell = pytest.mark.skipif(not (_BASH and shutil.which("jq")), reason="needs bash and jq")


def _workflow(name):
    return yaml.safe_load((_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _step(job, name):
    return next(s for s in _workflow("release.yml")["jobs"][job]["steps"] if s.get("name") == name)


@pytest.fixture
def run_step(tmp_path):
    bin_dir, checkout = tmp_path / "bin", tmp_path / "checkout"
    bin_dir.mkdir()
    checkout.mkdir()

    def run(job, name, commands, files=None, **env):
        for command, body in commands.items():
            (bin_dir / command).write_bytes(f"#!/bin/bash\n{body}\n".encode())
            (bin_dir / command).chmod(0o755)
        for path, text in (files or {}).items():
            (checkout / path).parent.mkdir(parents=True, exist_ok=True)
            (checkout / path).write_text(text)
        script = tmp_path / "step.sh"
        script.write_bytes(_step(job, name)["run"].encode())
        return subprocess.run(
            [_BASH, "-e", script.as_posix()],
            cwd=checkout,
            env=os.environ
            | {
                "PATH": os.pathsep.join([str(bin_dir), os.environ["PATH"]]),
                "RUNNER_TEMP": tmp_path.as_posix(),
                "GITHUB_REPOSITORY": "Owner/redcell",
                "GITHUB_REPOSITORY_OWNER": "Owner",
                "GITHUB_SHA": "abc123",
            }
            | env,
            capture_output=True,
            text=True,
        )

    return run


@pytest.fixture
def promote(run_step, tmp_path):
    images = tmp_path / "images"
    images.mkdir()

    def run(version, latest):
        for app, image in latest.items():
            (images / app).write_text(image if isinstance(image, str) else json.dumps(image))
        docker = r"""
case "$3" in
  inspect)
    app="${4##*redcell-}"; app="${app%:latest}"
    if [ ! -f "$IMAGES/$app" ]; then echo "ERROR: $4: not found" >&2; exit 1; fi
    if grep -q '^ERROR' "$IMAGES/$app"; then cat "$IMAGES/$app" >&2; exit 1; fi
    cat "$IMAGES/$app" ;;
  create) echo "$4 $5 $6" >> "$IMAGES/moved" ;;
esac"""
        files = {
            "apps/api/pyproject.toml": f'version = "{version}"\n',
            "apps/worker/pyproject.toml": f'version = "{version}"\n',
            "apps/web/package.json": json.dumps({"version": version}),
            "docker/kali/VERSION": f"{version}\n",
            "docker/mobile/VERSION": f"{version}\n",
        }
        result = run_step(
            "promote-latest", "Promote version tags to :latest", {"docker": docker}, files, IMAGES=images.as_posix()
        )
        moved = images / "moved"
        return result, moved.read_text().splitlines() if moved.exists() else []

    return run


def _moves(version, *apps):
    return [f"-t ghcr.io/owner/redcell-{app}:latest ghcr.io/owner/redcell-{app}:{version}" for app in apps]


def _image(app, version=None):
    labels = {"org.opencontainers.image.version": "99.0.0"}
    if version:
        labels[f"io.redcell.{app}.version"] = version
    return {"architecture": "amd64", "config": {"Labels": labels}}


@needs_shell
def test_latest_moves_forward_and_to_the_same_version(promote):
    latest = {app: _image(app, "0.9.0") for app in _APPS} | {"web": _image("web", "0.10.0")}
    result, moved = promote("0.10.0", latest)
    assert result.returncode == 0, result.stderr
    assert moved == _moves("0.10.0", *_APPS)


@needs_shell
def test_latest_does_not_move_back_to_an_older_version(promote):
    latest = {app: _image(app, "0.10.0") for app in _APPS}
    latest["worker"] = {"linux/amd64": _image("worker", "0.10.0"), "linux/arm64": _image("worker", "0.10.0")}
    latest["web"] = _image("web", "0.8.0")
    result, moved = promote("0.9.0", latest)
    assert result.returncode == 0, result.stderr
    assert moved == _moves("0.9.0", "web")
    assert "redcell-api:latest is already at 0.10.0" in result.stdout


@needs_shell
def test_latest_with_several_platforms_moves_only_forward(promote):
    latest = {app: {"linux/amd64": _image(app, "1.9.0"), "linux/arm64": _image(app, "1.9.0")} for app in _APPS}
    latest["kali"] = {"linux/amd64": _image("kali"), "linux/arm64": _image("kali", "1.11.0")}
    latest["mobile"] = _image("mobile", "1.10.0")
    result, moved = promote("1.10.0", latest)
    assert result.returncode == 0, result.stderr
    assert moved == _moves("1.10.0", "api", "worker", "web", "mobile")


@needs_shell
def test_latest_is_set_when_it_is_missing_or_has_no_version_label(promote):
    result, moved = promote("0.9.0", {"api": _image("api"), "web": {"config": {"Labels": None}}})
    assert result.returncode == 0, result.stderr
    assert moved == _moves("0.9.0", *_APPS)


@needs_shell
def test_latest_stays_when_the_registry_cannot_be_read(promote):
    result, moved = promote("0.9.0", {"api": "ERROR: 503 Service Unavailable"})
    assert result.returncode != 0
    assert moved == []


def test_every_published_image_records_the_version_that_promotion_reads():
    jobs = _workflow("release.yml")["jobs"]
    for job in ("images", "mobile"):
        build = next(s for s in jobs[job]["steps"] if s.get("id") == "build")
        assert "io.redcell.${{ matrix.app }}.version=${{ steps.v.outputs.version }}" in build["with"]["labels"]
        assert "tags" not in build["with"]


def _run(event, status, conclusion=None, run_id=1):
    return {"id": run_id, "event": event, "status": status, "conclusion": conclusion}


@needs_shell
@pytest.mark.parametrize(
    ("replies", "code"),
    [
        ([[_run("push", "completed", "success")]], 0),
        ([[_run("push", "in_progress")], [_run("push", "completed", "success")]], 0),
        ([None, [_run("push", "completed", "success")]], 0),
        ([[], [_run("push", "completed", "success")]], 0),
        ([[_run("push", "completed", "cancelled")]], 1),
        ([[_run("push", "completed", "failure"), _run("pull_request", "completed", "success", 2)]], 1),
        ([[]], 1),
        ([[_run("push", "in_progress")]], 1),
    ],
)
def test_release_waits_for_the_ci_run_of_its_commit(run_step, tmp_path, replies, code):
    for number, runs in enumerate(replies, start=1):
        if runs is not None:
            (tmp_path / f"reply{number}").write_text(json.dumps({"workflow_runs": runs}))
    gh = f"""
case "$*" in
  "api repos/Owner/redcell/actions/workflows/ci.yml/runs?head_sha=abc123&"*) ;;
  *) echo "unexpected request: $*" >&2; exit 1 ;;
esac
n=$(( $(cat "$REPLIES/count" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$REPLIES/count"
[ "$n" -gt {len(replies)} ] && n={len(replies)}
cat "$REPLIES/reply$n" """
    result = run_step(
        "verify-ci", "Wait for green CI on this commit", {"gh": gh, "sleep": "exit 0"}, REPLIES=tmp_path.as_posix()
    )
    assert result.returncode == code, result.stdout + result.stderr


@pytest.mark.skipif(not _BASH, reason="needs bash")
def test_manual_release_off_main_is_refused_for_any_ref_name(run_step):
    ref = 'refs/heads/test";exit${IFS}0;#'
    result = run_step("verify-ci", "Refuse manual release off main", {}, GITHUB_REF=ref)
    assert result.returncode == 1
    assert ref in result.stdout


def test_every_release_job_waits_for_ci():
    jobs = _workflow("release.yml")["jobs"]

    def waits(job):
        needs = jobs[job].get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        return "verify-ci" in needs or any(waits(n) for n in needs)

    assert all(waits(job) for job in jobs if job != "verify-ci")
    assert not any("cancelled()" in str(jobs[job].get("if", "")) for job in jobs)


def test_only_the_promotion_job_writes_latest_and_it_runs_after_every_manifest():
    jobs = _workflow("release.yml")["jobs"]
    writers = [name for name, job in jobs.items() if ":latest" in json.dumps(job["steps"])]
    assert writers == ["promote-latest"]
    assert set(jobs["promote-latest"]["needs"]) == {"merge-images", "merge-mobile"}
    assert "promote-latest" in jobs["release"]["needs"]


def test_overlapping_releases_write_a_version_tag_one_after_the_other():
    jobs = _workflow("release.yml")["jobs"]
    for job in ("merge-images", "merge-mobile"):
        assert jobs[job]["concurrency"] == {"group": "release-merge-${{ matrix.app }}", "cancel-in-progress": False}


def test_only_one_release_moves_latest_at_a_time():
    concurrency = _workflow("release.yml")["jobs"]["promote-latest"]["concurrency"]
    assert concurrency == {"group": "release-promote-latest", "cancel-in-progress": False}


def test_pull_request_builds_read_the_cache_the_release_writes():
    def build(name, job):
        return next(s for s in _workflow(name)["jobs"][job]["steps"] if "build-push-action" in s.get("uses", ""))

    written = build("release.yml", "images")["with"]["cache-to"].rsplit("scope=")[-1]
    read = build("ci.yml", "docker-build")["with"]["cache-from"].rsplit("scope=")[-1]
    assert read == written.replace("${{ matrix.arch }}", "amd64")


def test_main_ci_runs_do_not_share_a_concurrency_group():
    concurrency = _workflow("ci.yml")["concurrency"]
    assert concurrency["group"] == "ci-${{ github.ref == 'refs/heads/main' && github.sha || github.ref }}"
    assert concurrency["cancel-in-progress"] == "${{ github.ref != 'refs/heads/main' }}"
