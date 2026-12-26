import asyncio

import pytest
from redcell_core.engine.execution import DeviceHostBackend, LocalDockerBackend, RemoteDockerBackend

_FULL_DISK = ("3f4a: Extracting\nfailed to register layer: write /usr/share/metasploit-framework/x: "
              "no space left on device\n")
_IMAGE = "ghcr.io/martian56/redcell-kali:latest"


def _docker_that_prints(monkeypatch, output: str) -> None:
    class Proc:
        returncode = 1

        class stdout:
            @staticmethod
            async def read():
                return output.encode()

        async def wait(self):
            return 1

    async def spawn(*args, **kwargs):
        return Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)


async def test_a_full_disk_is_named_when_the_local_pull_fails(monkeypatch):
    _docker_that_prints(monkeypatch, _FULL_DISK)
    with pytest.raises(RuntimeError, match="not enough free disk space on the REDCELL server") as err:
        await LocalDockerBackend(_IMAGE)._pull()
    assert _IMAGE in str(err.value)


async def test_other_pull_errors_keep_their_own_reason(monkeypatch):
    _docker_that_prints(monkeypatch, "Error response from daemon: manifest unknown\n")
    with pytest.raises(RuntimeError, match="failed: Error response from daemon: manifest unknown"):
        await LocalDockerBackend(_IMAGE)._pull()


def _failing_pull(output: str):
    async def shell(cmd: str) -> tuple[int, str]:
        return 1, output if cmd.startswith("docker pull") else ""

    return shell


async def test_a_full_disk_on_a_remote_server_stops_before_sending_the_image(monkeypatch):
    backend = RemoteDockerBackend("203.0.113.7", "root", image=_IMAGE)

    async def not_called():
        raise AssertionError("the image must not be transferred to a full disk")

    monkeypatch.setattr(backend, "_sh", _failing_pull(_FULL_DISK))
    monkeypatch.setattr(backend, "_local_image_present", not_called)
    monkeypatch.setattr(backend, "_transfer_image", not_called)
    with pytest.raises(RuntimeError, match="not enough free disk space on 203.0.113.7"):
        await backend._ensure_image(None)


async def test_a_full_disk_is_named_when_the_android_image_pull_fails(monkeypatch):
    backend = DeviceHostBackend("203.0.113.7", "root")
    monkeypatch.setattr(backend, "_host_sh", _failing_pull(_FULL_DISK))
    with pytest.raises(RuntimeError, match="not enough free disk space"):
        await backend._ensure_redroid_image(None)
