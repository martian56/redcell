"""The production compose file generates its passwords and no service starts before they are in place."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_compose_keys import load_compose_yaml

_COMPOSE = Path(__file__).resolve().parents[3] / "docker-compose.yml"
_SERVICES = load_compose_yaml(_COMPOSE)["services"]
_SH = shutil.which("sh")


def _init_secrets(folder: Path, **env: str) -> None:
    script = _SERVICES["init-secrets"]["command"][0].replace("$$", "$").replace("/run/redcell", folder.as_posix())
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])
    subprocess.run([_SH, "-c", script], env={**os.environ, "POSTGRES_PASSWORD": "", **env, "PATH": path},
                   check=True, capture_output=True)


def _value(folder: Path, name: str) -> str:
    return (folder / name).read_text().strip()


@pytest.mark.skipif(_SH is None, reason="needs sh")
@pytest.mark.parametrize("configured", ["", "redcell"])
def test_the_database_password_is_generated_once(tmp_path, configured):
    _init_secrets(tmp_path, POSTGRES_PASSWORD=configured)
    first = _value(tmp_path, "postgres_password")
    assert len(first) >= 32
    _init_secrets(tmp_path, POSTGRES_PASSWORD=configured)
    assert _value(tmp_path, "postgres_password") == first


@pytest.mark.skipif(_SH is None, reason="needs sh")
def test_a_database_password_set_by_the_operator_is_used(tmp_path):
    _init_secrets(tmp_path)
    _init_secrets(tmp_path, POSTGRES_PASSWORD="chosen-by-me")
    assert _value(tmp_path, "postgres_password") == "chosen-by-me"
    _init_secrets(tmp_path)
    assert _value(tmp_path, "postgres_password") == "chosen-by-me"


@pytest.mark.skipif(_SH is None, reason="needs sh")
def test_the_redis_password_is_generated_once(tmp_path):
    _init_secrets(tmp_path)
    first = _value(tmp_path, "redis_password")
    assert len(first) >= 32 and first != _value(tmp_path, "postgres_password")
    _init_secrets(tmp_path)
    assert _value(tmp_path, "redis_password") == first


@pytest.mark.skipif(_SH is None, reason="needs sh")
def test_redis_reads_its_password_from_standard_input(tmp_path):
    (tmp_path / "redis_password").write_text("generated-token\n")
    entrypoint = tmp_path / "docker-entrypoint.sh"
    entrypoint.write_text('#!/bin/sh\necho "$@"\ncat\n', newline="\n")
    entrypoint.chmod(0o755)
    script = _SERVICES["redis"]["command"][0].replace("$$", "$").replace("/run/redcell", tmp_path.as_posix())
    path = os.pathsep.join([str(tmp_path), os.environ["PATH"]])
    out = subprocess.run([_SH, "-c", script], env={**os.environ, "PATH": path}, check=True, capture_output=True,
                         text=True).stdout
    assert out.splitlines() == ["redis-server -", "requirepass generated-token"]


def test_redis_waits_for_its_password():
    redis = _SERVICES["redis"]
    assert redis["depends_on"]["init-secrets"]["condition"] == "service_completed_successfully"
    assert "REDISCLI_AUTH" in redis["healthcheck"]["test"][1]


@pytest.mark.parametrize("service", ["api", "worker", "migrate"])
def test_app_services_wait_for_the_database_password(service):
    waits = _SERVICES[service]["depends_on"]
    assert waits["postgres-password"]["condition"] == "service_completed_successfully"
    env = _SERVICES[service]["environment"]
    assert env["REDCELL_DATABASE_PASSWORD_FILE"] == "/run/redcell/postgres_password"
    assert env["REDCELL_REDIS_PASSWORD_FILE"] == "/run/redcell/redis_password"


def test_postgres_takes_its_password_from_the_secrets_volume():
    postgres, rotate = _SERVICES["postgres"], _SERVICES["postgres-password"]
    assert postgres["environment"]["POSTGRES_PASSWORD_FILE"] == "/run/redcell/postgres_password"
    assert "POSTGRES_PASSWORD" not in postgres["environment"]
    assert postgres["depends_on"]["init-secrets"]["condition"] == "service_completed_successfully"
    assert rotate["depends_on"]["postgres"]["condition"] == "service_healthy"
    socket = "redcell_pg_socket:/var/run/postgresql"
    assert socket in postgres["volumes"] and socket in rotate["volumes"]
