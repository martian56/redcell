"""Dynamic mobile actions against a redroid Android device over ADB + Frida.

The commands run inside the mobile-tools container (adb, frida, objection) that
the DeviceHostBackend brings up; adb talks to the device at 127.0.0.1:5555 and
frida is reached over an adb-forwarded port."""

from __future__ import annotations

import shlex
from dataclasses import dataclass

FRIDA_PORT = 27042
DEVICE_SERIAL = "127.0.0.1:5555"

_FRIDA_ARCH = {
    "x86_64": "x86_64",
    "arm64-v8a": "arm64",
    "x86": "x86",
    "armeabi-v7a": "arm",
    "armeabi": "arm",
}

SSL_UNPIN_STARTUP = "android sslpinning disable"


def frida_arch(abi: str) -> str:
    return _FRIDA_ARCH.get((abi or "").strip(), (abi or "").strip())


def frida_server_url(version: str, abi: str) -> str:
    return (f"https://github.com/frida/frida/releases/download/{version}/"
            f"frida-server-{version}-android-{frida_arch(abi)}.xz")


def _q(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def _device_arg(s: str) -> str:
    """One argument for a device command, quoted for the local shell and again for the device shell."""
    return shlex.quote(shlex.quote(s))


def adb(rest: str, serial: str = DEVICE_SERIAL) -> str:
    return f"adb -s {serial} {rest}"


def connect(serial: str = DEVICE_SERIAL) -> str:
    return f"adb connect {serial} >/dev/null 2>&1"


def _must(command: str, step: str) -> str:
    return f"{command} || {{ echo 'frida_setup failed: {step}'; exit 1; }}"


def frida_setup_script(version: str, abi: str, serial: str = DEVICE_SERIAL) -> str:
    url = frida_server_url(version, abi)
    return "; ".join([
        connect(serial),
        f"adb -s {serial} root >/dev/null 2>&1 || true",
        "sleep 2",
        connect(serial),
        _must(f"curl -fsSL {_q(url)} -o /tmp/fs.xz", "download"),
        _must("xz -d -f /tmp/fs.xz", "unpack"),
        _must(f"adb -s {serial} push /tmp/fs /data/local/tmp/frida-server >/dev/null", "push"),
        _must(f"adb -s {serial} shell chmod 755 /data/local/tmp/frida-server", "chmod"),
        f"adb -s {serial} shell 'pkill -f frida-server >/dev/null 2>&1 || true'",
        f"adb -s {serial} shell 'nohup /data/local/tmp/frida-server >/dev/null 2>&1 &'",
        "sleep 3",
        _must(f"adb -s {serial} forward tcp:{FRIDA_PORT} tcp:{FRIDA_PORT} >/dev/null", "forward"),
        _must(f"timeout 15 {frida_ps()} >/dev/null", "server check"),
        f"echo frida-server {version} started",
    ])


def frida_ps() -> str:
    return f"frida-ps -H 127.0.0.1:{FRIDA_PORT}"


FRIDA_START_GRACE = 20


def frida_run_script(package: str, script_path: str, timeout: int = 30) -> str:
    return (f"timeout {timeout + FRIDA_START_GRACE} frida -H 127.0.0.1:{FRIDA_PORT} -f {_q(package)} "
            f"-l {_q(script_path)} -q -t {timeout} --exit-on-error")


def objection_startup(package: str, startup: str, timeout: int = 40) -> str:
    return (f"timeout {timeout} objection -N -h 127.0.0.1 -P {FRIDA_PORT} -n {_q(package)} "
            f"start --startup-command {_q(startup)}")


def objection_exit_ok(exit_code: int) -> bool:
    return exit_code in (0, 124)


def pick_apk(folder: str) -> str:
    return (f"apk=$(ls {folder}/*.apk 2>/dev/null | head -1); "
            f"[ -n \"$apk\" ] || {{ echo 'no APK staged in {folder} (adb cannot install an AAB)'; exit 2; }}")


def install(remote_apk: str) -> str:
    return adb(f"install -r -g {_q(remote_apk)}")


def packages(third_party_only: bool = True) -> str:
    flag = " -3" if third_party_only else ""
    return adb(f"shell pm list packages{flag}")


def launch(package: str) -> str:
    return adb(f"shell monkey -p {_device_arg(package)} -c android.intent.category.LAUNCHER 1")


def device_shell(command: str) -> str:
    return adb(f"shell {_q(command)}")


def input_action(kind: str, value: str) -> str:
    if kind == "text":
        # Android's `input text` interprets %s as space and runs inside the device shell.
        encoded = value.replace(" ", "%s")
        return adb(f"shell {_q(f'input text {_q(encoded)}')}")
    args = ["keyevent" if kind == "key" else kind, *value.split()]
    return adb(f"shell input {' '.join(_device_arg(a) for a in args)}")


def _adb_b64(rest: str) -> str:
    tmp = "/tmp/rc-mobile-$$.b64"
    return (f"{adb(rest)} > {tmp} || {{ rc=$?; rm -f {tmp}; exit $rc; }}; "
            f"base64 -w0 < {tmp}; rc=$?; rm -f {tmp}; exit $rc")


def pull_b64(remote_path: str) -> str:
    return _adb_b64(f"shell -T {_q(f'cat -- {_q(remote_path)}')}")


def screencap_b64() -> str:
    return _adb_b64("shell -T screencap -p")


@dataclass
class MobileResult:
    ok: bool
    output: str
    detail: str = ""
