import os
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_PAST_THE_CHECK = "REDCELL_DEPLOY_MODE must be ip, domain or proxy."


def _deploy(tmp_path: Path, env_file: str | None, **env: str) -> subprocess.CompletedProcess:
    shutil.copy(_ROOT / "deploy.sh", tmp_path / "deploy.sh")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text("#!/bin/sh\nexit 0\n", newline="\n")
    docker.chmod(0o755)
    if env_file is not None:
        (tmp_path / ".env").write_text(env_file, newline="\n")
    base = {k: v for k, v in os.environ.items() if not k.startswith("REDCELL_")}
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(["bash", str(tmp_path / "deploy.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=30, env={**base, "PATH": path, "REDCELL_DEPLOY_MODE": "none", **env})


@pytest.mark.skipif(os.name == "nt", reason="deploy.sh runs on Linux")
@pytest.mark.parametrize("line", ["admin", '"admin"', "'admin'", " admin ", "admin # change me", "first\nREDCELL_ADMIN_PASSWORD=admin"])
def test_deploy_refuses_the_dev_admin_password(tmp_path, line):
    out = _deploy(tmp_path, f"REDCELL_ENV=dev\nREDCELL_ADMIN_PASSWORD={line}\n")
    assert out.returncode == 1
    assert 'REDCELL_ADMIN_PASSWORD is set to "admin"' in out.stderr
    assert _PAST_THE_CHECK not in out.stdout


@pytest.mark.skipif(os.name == "nt", reason="deploy.sh runs on Linux")
def test_deploy_refuses_the_dev_admin_password_from_the_shell(tmp_path):
    out = _deploy(tmp_path, "REDCELL_ADMIN_PASSWORD=a-real-one\n", REDCELL_ADMIN_PASSWORD="admin")
    assert 'REDCELL_ADMIN_PASSWORD is set to "admin"' in out.stderr


@pytest.mark.skipif(os.name == "nt", reason="deploy.sh runs on Linux")
@pytest.mark.parametrize("env_file", [None, "", "REDCELL_ADMIN_PASSWORD=\n", "# REDCELL_ADMIN_PASSWORD=admin\n",
                                      "REDCELL_ADMIN_PASSWORD=administrator\n", "example"])
def test_deploy_continues_with_any_other_password(tmp_path, env_file):
    if env_file == "example":
        env_file = (_ROOT / ".env.example").read_text(encoding="utf-8")
    out = _deploy(tmp_path, env_file)
    assert _PAST_THE_CHECK in out.stdout


def test_the_example_env_leaves_dev_only_values_out():
    lines = (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    names = {line.partition("=")[0] for line in lines if line and not line.startswith("#")}
    assert not names & {"REDCELL_ENV", "REDCELL_ADMIN_PASSWORD", "REDCELL_COOKIE_SECURE"}


@pytest.mark.skipif(os.name == "nt", reason="deploy.sh runs on Linux")
@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_deploy_help_prints_options_without_side_effects(tmp_path, flag):
    shutil.copy(_ROOT / "deploy.sh", tmp_path / "deploy.sh")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    called = tmp_path / "docker-called"
    docker = bin_dir / "docker"
    docker.write_text(f"#!/bin/sh\ntouch '{called}'\n", newline="\n")
    docker.chmod(0o755)
    base = {k: v for k, v in os.environ.items() if not k.startswith("REDCELL_")}
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    out = subprocess.run(
        ["bash", str(tmp_path / "deploy.sh"), flag],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=tmp_path,
        env={**base, "PATH": path},
    )
    assert out.returncode == 0
    assert "REDCELL_DEPLOY_MODE" in out.stdout
    assert "REDCELL_DOMAIN" in out.stdout
    assert "REDCELL_ACCEPT_HTTP" in out.stdout
    assert "REDCELL_INSTALL_DOCKER" in out.stdout
    assert "REDCELL_DEPLOY_VERSION" in out.stdout
    assert not called.exists()
    assert not (tmp_path / ".env").exists()


@pytest.mark.skipif(os.name == "nt", reason="deploy.sh runs on Linux")
@pytest.mark.parametrize("args", [["help"], ["-help"], ["--usage"], ["--foo", "--help"], [""]])
def test_deploy_refuses_unknown_arguments(tmp_path, args):
    shutil.copy(_ROOT / "deploy.sh", tmp_path / "deploy.sh")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    called = tmp_path / "docker-called"
    docker = bin_dir / "docker"
    docker.write_text(f"#!/bin/sh\ntouch '{called}'\n", newline="\n")
    docker.chmod(0o755)
    base = {k: v for k, v in os.environ.items() if not k.startswith("REDCELL_")}
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    out = subprocess.run(["bash", str(tmp_path / "deploy.sh"), *args], stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=30, env={**base, "PATH": path, "REDCELL_DEPLOY_MODE": "none"})
    assert out.returncode == 2
    assert "Usage: ./deploy.sh" in out.stderr
    assert out.stdout == ""
    assert not called.exists()
    assert not (tmp_path / ".env").exists()
