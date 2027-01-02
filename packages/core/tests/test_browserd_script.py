import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "docker/kali/rc-browserd"

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="rc-browserd runs in the Linux container")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_start_that_times_out_stops_what_it_started(tmp_path):
    script = tmp_path / "rc-browserd"
    script.write_text(_SCRIPT.read_text(encoding="utf-8").replace("/tmp/", f"{tmp_path}/"), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    started = tmp_path / "started"
    hang = f'echo $$ >> "{started}"; exec {shutil.which("sleep")} 60'
    stubs = {
        "Xvfb": hang,
        "chromium": hang,
        "x11vnc": "exit 0",
        "curl": "exit 1",
        "sleep": f'exec {shutil.which("sleep")} 0.02',
        "pkill": f'echo "$@" >> "{tmp_path / "pkill_args"}"',
    }
    for name, body in stubs.items():
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}

    out = subprocess.run(["sh", str(script), "start"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=30, env=env)

    pids = [int(line) for line in started.read_text().split()]
    try:
        assert out.returncode == 1
        assert "browser failed to start" in out.stderr
        assert len(pids) == 2
        deadline = time.monotonic() + 5
        while any(map(_alive, pids)) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not [pid for pid in pids if _alive(pid)]
        assert "x11vnc" in (tmp_path / "pkill_args").read_text()
        assert not (tmp_path / "rc-browser.pids").exists()
    finally:
        for pid in filter(_alive, pids):
            os.kill(pid, 9)
