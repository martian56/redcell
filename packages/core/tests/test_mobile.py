import base64
import os
import shlex
import subprocess

import pytest
from redcell_core.engine import mobile
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.run import browser_mobile
from redcell_core.engine.run.browser_mobile import BrowserMobileMixin
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import ids


def test_frida_arch_maps_android_abis():
    assert mobile.frida_arch("x86_64") == "x86_64"
    assert mobile.frida_arch("arm64-v8a") == "arm64"
    assert mobile.frida_arch("armeabi-v7a") == "arm"
    assert mobile.frida_arch("weird") == "weird"


def test_frida_server_url():
    url = mobile.frida_server_url("17.18.0", "arm64-v8a")
    assert url == ("https://github.com/frida/frida/releases/download/17.18.0/"
                   "frida-server-17.18.0-android-arm64.xz")


def test_setup_script_roots_and_forwards():
    s = mobile.frida_setup_script("17.18.0", "x86_64")
    assert "adb -s 127.0.0.1:5555 root" in s
    assert "frida-server-17.18.0-android-x86_64.xz" in s
    assert f"forward tcp:{mobile.FRIDA_PORT} tcp:{mobile.FRIDA_PORT}" in s
    assert "/data/local/tmp/frida-server" in s


def test_install_and_packages_builders():
    assert "install -r -g" in mobile.install("/root/assessment/app.apk")
    assert mobile.packages(True).endswith("pm list packages -3")
    assert mobile.packages(False).endswith("pm list packages")


def test_input_action_variants():
    assert mobile.input_action("tap", "200 400").endswith("input tap 200 400")
    assert "input text" in mobile.input_action("text", "hello")
    assert "input keyevent" in mobile.input_action("key", "KEYCODE_HOME")

    for raw, expected in [
        ("hello world", "hello%sworld"),
        ("it's $1 \"a b\"", "it's%s$1%s\"a%sb\""),
    ]:
        local_tokens = shlex.split(mobile.input_action("text", raw))
        shell_idx = local_tokens.index("shell")
        device_cmd = " ".join(local_tokens[shell_idx + 1:])
        assert shlex.split(device_cmd) == ["input", "text", expected]


@pytest.mark.parametrize("value", ["1 2; echo extra", "1 2 && echo extra", "$(echo extra)", "`echo extra`", "1\necho extra"])
@pytest.mark.parametrize("kind", ["tap", "key", "swipe", "tap;echo"])
def test_input_values_cannot_add_a_command(tmp_path, kind, value):
    out = _run_with_fake_adb(tmp_path, mobile.input_action(kind, value), input='printf "<%s>" "$@"')
    words = ["keyevent" if kind == "key" else kind, *value.split()]
    assert out.stdout == "".join(f"<{w}>" for w in words), out.stderr


def test_launch_passes_the_package_as_one_word(tmp_path):
    out = _run_with_fake_adb(tmp_path, mobile.launch("com.x.app; echo $(id) 'a'"), monkey='printf "<%s>" "$@"')
    assert out.stdout == "<-p><com.x.app; echo $(id) 'a'><-c><android.intent.category.LAUNCHER><1>"


def test_frida_run_uses_current_cli_options_and_reports_script_errors():
    cmd = mobile.frida_run_script("com.x.app", "/tmp/h.js", timeout=45)
    assert cmd.startswith("timeout 65 frida -H 127.0.0.1:27042")
    assert "-f 'com.x.app'" in cmd
    assert "-l '/tmp/h.js'" in cmd
    assert "-q -t 45 --exit-on-error" in cmd
    assert "--no-pause" not in cmd
    assert "; true" not in cmd


def test_objection_startup_uses_current_cli_options_and_preserves_timeout():
    cmd = mobile.objection_startup("com.x.app", "android sslpinning disable", timeout=55)
    assert "timeout 55 objection -N -h 127.0.0.1 -P 27042 -n 'com.x.app'" in cmd
    assert "start --startup-command 'android sslpinning disable'" in cmd
    assert " -p 27042" not in cmd
    assert " -g " not in cmd
    assert "explore" not in cmd
    assert "; true" not in cmd


def test_objection_exit_status_accepts_only_success_or_expected_timeout():
    assert mobile.objection_exit_ok(0)
    assert mobile.objection_exit_ok(124)
    assert not mobile.objection_exit_ok(1)
    assert not mobile.objection_exit_ok(2)


def test_pick_apk_skips_an_aab_that_sorts_first(tmp_path):
    (tmp_path / "app.aab").write_bytes(b"")
    (tmp_path / "app.apk").write_bytes(b"")
    script = mobile.pick_apk('.') + '; echo "$apk"'
    out = subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert out.strip().endswith("/app.apk")


_FAKE_ADB = """#!/bin/sh
shift 2
mode=$1
shift
[ "$1" = "-T" ] && shift
if [ "$mode" = "exec-out" ]; then
  sh -c "$*" 2>&1
  exit 0
fi
exec sh -c "$*"
"""


def _run_with_fake_adb(tmp_path, script, screencap="exit 1", input="exit 1", monkey="exit 1"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    device_tools = {"screencap": screencap, "input": input, "monkey": monkey}
    for name, body in {"adb": _FAKE_ADB, **{k: f"#!/bin/sh\n{v}\n" for k, v in device_tools.items()}}.items():
        stub = bin_dir / name
        stub.write_text(body, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(["sh", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)


def test_pull_reports_a_file_the_device_cannot_read(tmp_path):
    out = _run_with_fake_adb(tmp_path, mobile.pull_b64("missing.db"))
    assert out.returncode != 0
    assert out.stdout == ""
    assert "No such file" in out.stderr


def test_pull_returns_binary_files_unchanged_and_quotes_the_path(tmp_path):
    data = bytes(range(256)) + b"\r\n\x00\n"
    (tmp_path / "it's a $HOME file.db").write_bytes(data)
    out = _run_with_fake_adb(tmp_path, mobile.pull_b64("it's a $HOME file.db"))
    assert out.returncode == 0, out.stderr
    assert base64.b64decode(out.stdout, validate=True) == data


def test_screencap_reports_a_failed_device_command(tmp_path):
    out = _run_with_fake_adb(tmp_path, mobile.screencap_b64(), screencap="echo 'no display' >&2; exit 3")
    assert out.returncode == 3
    assert out.stdout == ""
    assert "no display" in out.stderr


class _Backend:
    kind = "device-host"

    def __init__(self, result):
        self.result = result

    async def run(self, command, on_output=None):
        return self.result


class _MobileRunner(BrowserMobileMixin):
    def __init__(self, result):
        self.backend = _Backend(result)
        self.run_id = "run-mobile"
        self.looted = []

    async def _hint_panel(self, *args, **kwargs):
        return None

    async def _event(self, *args, **kwargs):
        return None

    async def _record_loot(self, item):
        self.looted.append(item)


async def _mobile_call(monkeypatch, action, result):
    stored = []

    async def fake_put(bucket, key, data, content_type):
        stored.append((key, data, content_type))

    monkeypatch.setattr(browser_mobile.storage, "put", fake_put)
    runner = _MobileRunner(result)
    out = await runner._mobile({"action": action, "command": "/sdcard/notes.db"})
    return runner, stored, out


@pytest.mark.parametrize("action", ["screencap", "pull"])
@pytest.mark.parametrize("result", [
    ExecResult(exit_code=0, output=""),
    ExecResult(exit_code=1, output="adb: error: device offline\n"),
])
async def test_screencap_and_pull_fail_without_storing_on_empty_output_or_adb_error(monkeypatch, action, result):
    runner, stored, out = await _mobile_call(monkeypatch, action, result)
    assert out["ok"] is False
    assert stored == []
    assert runner.looted == []
    if result.exit_code != 0:
        assert "device offline" in out["error"]


async def test_screencap_stores_png_data(monkeypatch):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    result = ExecResult(exit_code=0, output=base64.b64encode(png).decode() + "\n")
    runner, stored, out = await _mobile_call(monkeypatch, "screencap", result)
    assert out["ok"] is True
    assert [(data, content_type) for _, data, content_type in stored] == [(png, "image/png")]
    assert len(runner.looted) == 1


async def test_screencap_rejects_non_png_data(monkeypatch):
    result = ExecResult(exit_code=0, output=base64.b64encode(b"not a png").decode())
    runner, stored, out = await _mobile_call(monkeypatch, "screencap", result)
    assert out["ok"] is False
    assert stored == []
    assert runner.looted == []


async def test_pull_stores_file_data(monkeypatch):
    data = b"sqlite data"
    result = ExecResult(exit_code=0, output=base64.b64encode(data).decode())
    runner, stored, out = await _mobile_call(monkeypatch, "pull", result)
    assert out["ok"] is True and out["bytes"] == len(data)
    assert [(data, content_type) for _, data, content_type in stored] == [(data, "application/octet-stream")]
    assert len(runner.looted) == 1


_STUBS = {
    "adb": """case "$*" in
  *" push "*) step=push ;;
  *" shell chmod "*) step=chmod ;;
  *" forward "*) step=forward ;;
  *) exit 0 ;;
esac""",
    "curl": "step=download",
    "xz": "step=unpack",
    "frida-ps": 'step="server check"',
    "timeout": 'shift; exec "$@"',
    "sleep": "exit 0",
}


class _FridaDevice:
    kind = "device-host"

    def __init__(self, stub_dir, failing_step):
        for name, body in _STUBS.items():
            stub = stub_dir / name
            stub.write_text(
                f'#!/bin/sh\n{body}\n[ "$step" != "$FAILING_STEP" ] || {{ echo "$step broke" >&2; exit 1; }}\n'
            )
            stub.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{stub_dir}{os.pathsep}{os.environ['PATH']}", "FAILING_STEP": failing_step}

    async def run(self, command, on_output=None):
        if command == "frida --version":
            return ExecResult(exit_code=0, output="17.32.3\n")
        if "getprop" in command:
            return ExecResult(exit_code=0, output="x86_64\n")
        done = subprocess.run(
            ["sh", "-c", command], env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        return ExecResult(exit_code=done.returncode, output=done.stdout)


async def _frida_setup(stub_dir, failing_step=""):
    runner = LiveRunner(None, ids.new_id("run-frida"))
    runner.backend = _FridaDevice(stub_dir, failing_step)
    return await runner._mobile({"action": "frida_setup"})


@pytest.mark.parametrize("step", ["download", "unpack", "push", "chmod", "forward", "server check"])
async def test_frida_setup_reports_the_failed_step(tmp_path, step):
    result = await _frida_setup(tmp_path, step)
    assert not result["ok"]
    assert f"{step} broke" in result["output"]
    assert f"frida_setup failed: {step}" in result["output"]
    assert "started" not in result["output"]


async def test_frida_setup_succeeds_when_the_server_answers(tmp_path):
    result = await _frida_setup(tmp_path)
    assert result["ok"]
    assert "frida-server 17.32.3 started" in result["output"]
