import shlex
import subprocess

from redcell_core.engine import mobile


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
