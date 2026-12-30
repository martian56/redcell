import os
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(os.name == "nt", reason="deploy.sh runs on Linux")


def _deploy(tmp_path: Path, free_gb: int, has_kali: bool, driver_status: str = "[[Backing Filesystem extfs]]",
            deploy_script=lambda text: text) -> str:
    script = (_ROOT / "deploy.sh").read_text(encoding="utf-8")
    (tmp_path / "deploy.sh").write_text(deploy_script(script), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = {
        "docker": f'case "$1 $2" in "image inspect") exit {0 if has_kali else 1} ;; '
                  f'"info --format") case "$3" in *DriverStatus*) echo "{driver_status}" ;; *) echo / ;; esac ;; esac',
        "df": f'printf "%s\\n" "$*" >> "{tmp_path / "df_args"}"; '
              f'echo "Filesystem 1024-blocks Used Available Capacity Mounted"; echo "disk 1 1 {free_gb * 1048576} 1% /"',
    }
    for name, body in stubs.items():
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "REDCELL_DEPLOY_MODE": "none"}
    env.pop("REDCELL_ADMIN_PASSWORD", None)
    out = subprocess.run(["bash", str(tmp_path / "deploy.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=30, env=env)
    assert "REDCELL_DEPLOY_MODE must be ip, domain or proxy." in out.stdout
    return out.stdout


@pytest.mark.parametrize(("free_gb", "has_kali", "warned"), [
    (12, False, True),
    (40, False, False),
    (12, True, False),
    (3, True, True),
])
def test_deploy_warns_when_the_disk_is_too_small(tmp_path, free_gb, has_kali, warned):
    out = _deploy(tmp_path, free_gb, has_kali)
    assert (f"WARNING: only {free_gb} GB is free" in out) is warned
    assert ("The first run downloads the Kali image" in out) is (warned and not has_kali)


def test_deploy_checks_the_containerd_disk_when_docker_keeps_images_there(tmp_path):
    store = tmp_path / "containerd"
    store.mkdir()
    out = _deploy(tmp_path, 12, False, driver_status="[[driver-type io.containerd.snapshotter.v1]]",
                  deploy_script=lambda text: text.replace("/var/lib/containerd", str(store)))
    assert f"the disk that holds Docker's images ({store})" in out
    assert (tmp_path / "df_args").read_text().splitlines() == [f"-Pk {store}"]
