import os
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(os.name == "nt", reason="dev.sh is a bash script")


@pytest.fixture
def checkout(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "apps/web").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    for name in ("scripts/dev.sh", ".env.example", "apps/web/.env.example"):
        shutil.copy(_ROOT / name, tmp_path / name)
    for tool in ("docker", "uv", "uvx", "bun"):
        stub = tmp_path / "bin" / tool
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    return tmp_path


def _start(checkout: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{checkout / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(["bash", str(checkout / "scripts/dev.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=30, env=env)


def _run(checkout: Path) -> str:
    out = _start(checkout)
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_dev_script_points_the_web_app_at_the_api(checkout):
    _run(checkout)
    lines = (checkout / "apps/web/.env").read_text().splitlines()
    assert "VITE_API_MODE=http" in lines
    assert "VITE_API_MODE=mock" not in lines
    assert "VITE_API_BASE_URL=http://localhost:8080/api/v1" in lines


@pytest.mark.parametrize(("line", "warned"), [("VITE_API_MODE=mock", True), ("", True), ("VITE_API_MODE=http", False)])
def test_dev_script_keeps_an_existing_web_env_and_says_when_it_is_demo_data(checkout, line, warned):
    web_env = checkout / "apps/web/.env"
    web_env.write_text(f"{line}\n")
    out = _run(checkout)
    assert web_env.read_text() == f"{line}\n"
    assert ("shows demo data" in out) is warned


def test_dev_script_stops_and_shows_the_error_when_the_seed_fails(checkout):
    (checkout / "bin/uv").write_text(
        '#!/bin/sh\nif [ "$*" = "run rc seed" ]; then echo "storage is down" >&2; exit 3; fi\n')
    out = _start(checkout)
    assert out.returncode == 3
    assert "storage is down" in out.stderr
    assert "starting api" not in out.stdout
