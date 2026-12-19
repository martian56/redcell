from redcell_core.capabilities import derive_capabilities

_LINUX = {"OSType": "linux", "OperatingSystem": "Ubuntu 26.04.1 LTS",
          "KernelVersion": "7.0.0-30-generic", "Architecture": "x86_64",
          "NCPU": 2, "MemTotal": 4_000_000_000}
_DESKTOP = {"OSType": "linux", "OperatingSystem": "Docker Desktop",
            "KernelVersion": "x", "Architecture": "x86_64", "NCPU": 4, "MemTotal": 8_000_000_000}


def _avail(caps):
    return {k: v["available"] for k, v in caps["features"].items()}


def test_native_linux_supports_everything():
    caps = derive_capabilities(_LINUX)
    assert caps["host"]["docker_reachable"] and caps["host"]["ram_gb"] == 3.7
    assert all(_avail(caps).values())


def test_docker_desktop_blocks_host_bound_features():
    a = _avail(derive_capabilities(_DESKTOP))
    assert a["live_execution"] is True
    assert a["reverse_shell_catch"] is False
    assert a["network_pivot"] is False
    assert a["dynamic_mobile"] is False


def test_no_docker_disables_all():
    caps = derive_capabilities(None)
    assert caps["host"]["docker_reachable"] is False
    assert not any(_avail(caps).values())


def test_vpn_client_runs_on_linux_and_docker_desktop_but_not_rootless():
    assert _avail(derive_capabilities(_LINUX))["vpn_client"] is True
    assert _avail(derive_capabilities(_DESKTOP))["vpn_client"] is True
    rootless = derive_capabilities({**_LINUX, "SecurityOptions": ["name=seccomp,profile=builtin", "name=rootless"]})
    assert rootless["features"]["vpn_client"]["available"] is False
    assert "rootless" in rootless["features"]["vpn_client"]["reason"]


async def test_probe_falls_back_to_the_docker_cli_when_the_socket_is_missing(monkeypatch):
    from redcell_core import capabilities as caps_mod

    async def no_socket():
        return None

    class Proc:
        returncode = 0

        async def communicate(self):
            return (b'{"OSType": "linux", "OperatingSystem": "Docker Desktop", "NCPU": 4}\n', b"")

    calls = []

    async def fake_exec(*args, **kwargs):
        calls.append(args)
        return Proc()

    monkeypatch.setattr(caps_mod, "_docker_info_socket", no_socket)
    monkeypatch.setattr(caps_mod.asyncio, "create_subprocess_exec", fake_exec)
    caps = await caps_mod.host_capabilities()
    assert calls and calls[0][:2] == ("docker", "info")
    assert caps["host"]["docker_reachable"] is True
    assert caps["features"]["vpn_client"]["available"] is True


async def test_probe_reports_unreachable_when_neither_path_works(monkeypatch):
    from redcell_core import capabilities as caps_mod

    async def nothing():
        return None

    monkeypatch.setattr(caps_mod, "_docker_info_socket", nothing)
    monkeypatch.setattr(caps_mod, "_docker_info_cli", nothing)
    caps = await caps_mod.host_capabilities()
    assert caps["host"]["docker_reachable"] is False
