"""REDCELL_REF picks both the checkout and, for a release tag, the image version."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[3]
_BASH = shutil.which("bash")
_GIT = shutil.which("git")


def test_every_redcell_image_follows_redcell_version():
    services = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    images = [s["image"] for s in services.values() if "redcell-" in s["image"]]
    assert len(images) == 5
    assert all(image.endswith(":${REDCELL_VERSION:-latest}") for image in images)


@pytest.fixture
def install(tmp_path):
    origin, copy, bin_dir = tmp_path / "origin", tmp_path / "copy", tmp_path / "bin"
    origin.mkdir()
    bin_dir.mkdir()
    for name, body in {"uname": "echo Linux", "docker": "exit 0", "sudo": 'exec "$@"'}.items():
        (bin_dir / name).write_bytes(f"#!/bin/sh\n{body}\n".encode())
        (bin_dir / name).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDCELL_")}
    env |= {
        "PATH": os.pathsep.join([str(bin_dir), env["PATH"]]),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.{origin.as_uri()}.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://github.com/martian56/redcell.git",
        "REDCELL_DIR": copy.as_posix(),
        "REDCELL_DEPLOY_MODE": "domain",
        "REDCELL_DOMAIN": "redcell.example.com",
    }

    def git(*args):
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
        return subprocess.run(
            [_GIT, *identity, *args], cwd=origin, env=env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(message):
        (origin / "release").write_text(message)
        git("add", "-A")
        git("commit", "-m", message)

    def run(ref=None):
        extra = {"REDCELL_REF": ref} if ref else {}
        return subprocess.run(
            [_BASH, (_ROOT / "install.sh").as_posix()], env=env | extra, capture_output=True, text=True
        )

    def state():
        lines = (copy / ".env").read_text().splitlines()
        return (copy / "release").read_text(), dict(line.split("=", 1) for line in lines).get("REDCELL_VERSION")

    git("init", "-b", "main")
    git("config", "core.autocrlf", "false")
    (origin / "docker-compose.yml").write_text("image: redcell-api:latest\n")
    shutil.copy(_ROOT / "deploy.sh", origin / "deploy.sh")
    git("add", "-A")
    git("update-index", "--chmod=+x", "deploy.sh")
    commit("old")
    git("tag", "v0.9.0")
    (origin / "docker-compose.yml").write_text("image: redcell-api:${REDCELL_VERSION:-latest}\n")
    commit("one")
    git("tag", "v1.0.0")
    commit("two")
    run.git = git
    run.copy = copy
    return run, state, commit


needs_shell = pytest.mark.skipif(_BASH is None or _GIT is None, reason="needs bash and git")


@needs_shell
def test_a_release_tag_pins_the_images_and_survives_a_rerun(install):
    run, state, commit = install
    assert run().returncode == 0
    assert state() == ("two", None)

    for ref in ("v1.0.0", None):
        result = run(ref)
        assert result.returncode == 0, result.stderr
        assert state() == ("one", "1.0.0")

    commit("three")
    result = run("main")
    assert result.returncode == 0, result.stderr
    assert state() == ("three", "")


@needs_shell
def test_a_first_install_of_a_tag_can_later_return_to_main(install):
    run, state, commit = install
    assert run("v1.0.0").returncode == 0
    assert state() == ("one", "1.0.0")

    result = run("main")
    assert result.returncode == 0, result.stderr
    assert state() == ("two", "")

    commit("three")
    assert run().returncode == 0
    assert state() == ("three", "")


@needs_shell
def test_a_tag_whose_compose_file_cannot_be_pinned_is_refused(install):
    run, _, _ = install
    result = run("v0.9.0")
    assert result.returncode == 1
    assert "cannot be pinned" in result.stdout


@needs_shell
def test_a_refused_tag_keeps_the_previous_checkout(install):
    run, state, _ = install
    assert run("v1.0.0").returncode == 0

    assert run("v0.9.0").returncode == 1
    result = run()
    assert result.returncode == 0, result.stderr
    assert state() == ("one", "1.0.0")


@needs_shell
def test_a_branch_named_like_a_release_is_not_pinned(install):
    run, state, _ = install
    run.git("branch", "v2.0.0")
    assert run("v1.0.0").returncode == 0

    result = run("v2.0.0")
    assert result.returncode == 0, result.stderr
    assert state() == ("two", "")


@needs_shell
def test_a_branch_that_shares_its_name_with_a_tag_keeps_following_the_branch(install):
    run, state, commit = install
    run.git("tag", "v2.0.0")
    run.git("checkout", "-b", "v2.0.0")
    result = run("v2.0.0")
    assert result.returncode == 0, result.stderr
    assert state() == ("two", "")

    for ref, message in ((None, "three"), ("v2.0.0", "four")):
        commit(message)
        result = run(ref)
        assert result.returncode == 0, result.stderr
        assert state() == (message, "")


@needs_shell
def test_an_old_checkout_that_runs_the_newest_images_is_not_deployed(install):
    run, state, _ = install
    assert run().returncode == 0
    run.git("-C", run.copy, "fetch", "origin", "tag", "v0.9.0")
    run.git("-C", run.copy, "checkout", "v0.9.0")
    before = (run.copy / ".env").read_text()

    result = run()
    assert result.returncode == 1
    assert "REDCELL_REF=main" in result.stdout
    assert "Pulling images" not in result.stdout
    assert (run.copy / ".env").read_text() == before

    compose = run.copy / "docker-compose.yml"
    compose.write_text(compose.read_text().replace(":latest", ":0.9.0"))
    result = run()
    assert result.returncode == 0, result.stderr
    assert "Pulling images" in result.stdout
    assert state() == ("old", None)


@needs_shell
def test_a_commit_can_be_installed_unless_its_compose_file_only_runs_the_newest_images(install):
    run, state, _ = install
    result = run(run.git("rev-parse", "v1.0.0"))
    assert result.returncode == 0, result.stderr
    assert state() == ("one", "")

    result = run(run.git("rev-parse", "v0.9.0"))
    assert result.returncode == 1
    assert "cannot be pinned" in result.stdout
    assert state() == ("one", "")
