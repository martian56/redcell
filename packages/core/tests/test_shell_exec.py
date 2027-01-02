import asyncio
import re

import pytest
from redcell_core.bus import Bus, shell_channel, shell_input_channel
from redcell_core.config import settings
from redcell_core.engine import pivot
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.tools import EXECUTOR_TOOLS, ORCHESTRATOR_TOOLS


class _FakeBus:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.subs: dict[str, list[asyncio.Queue]] = {}
        self.sent: list[str] = []

    async def subscribe(self, channel: str):
        q: asyncio.Queue = asyncio.Queue()
        self.subs.setdefault(channel, []).append(q)
        while True:
            yield await q.get()

    async def publish(self, channel: str, data: str) -> None:
        if channel.startswith("shellin:"):
            self.sent.append(data)
            shell_id = channel.split(":", 1)[1]
            reply = self.handler(data)
            if reply is not None:
                asyncio.create_task(self._emit(shell_channel(shell_id), reply))
        else:
            for q in self.subs.get(channel, []):
                await q.put(data)

    async def _emit(self, channel: str, data: str) -> None:
        await asyncio.sleep(0.01)
        for q in self.subs.get(channel, []):
            await q.put(data)


def _names(ts):
    return {t["function"]["name"] for t in ts}


def test_shell_exec_tool_exposed_to_both_tiers():
    assert "shell_exec" in _names(ORCHESTRATOR_TOOLS)
    assert "shell_exec" in _names(EXECUTOR_TOOLS)


@pytest.mark.asyncio
async def test_shell_exec_requires_shell_and_command():
    r = LiveRunner(bus=Bus(settings.redis_url), run_id="run-se")
    r.session_id = "ses-se"
    assert "error" in await r._shell_exec({})
    assert "error" in await r._shell_exec({"shellId": "sh1"})


@pytest.mark.asyncio
async def test_shell_exec_blocks_destructive():
    r = LiveRunner(bus=Bus(settings.redis_url), run_id="run-se")
    r.session_id = "ses-se"
    res = await r._shell_exec({"shellId": "sh1", "command": "rm -rf /"})
    assert "error" in res and "destructive" in res["error"]


@pytest.mark.asyncio
async def test_foothold_runner_detects_cmd_and_parses_errorlevel():
    pivot._SHELL_TYPES.pop("sh-cmd", None)

    def handle(data: str) -> str:
        if ":$?:%ERRORLEVEL%" in data:
            probe = re.search(r"echo (RC[0-9a-f]+):", data).group(1)
            return f"C:\\>echo {probe}:$?:%ERRORLEVEL%\r\n{probe}:$?:0\r\nC:\\>"
        marker = re.search(r"echo (RC[0-9a-f]+):%ERRORLEVEL%", data).group(1)
        return (f"C:\\>(call ) & whoami\ndesktop\\alice\r\n\r\nC:\\>echo {marker}:%ERRORLEVEL%\n"
                f"{marker}:2\r\n\r\nC:\\>")

    bus = _FakeBus(handle)
    runner = pivot.FootholdRunner(bus, "sh-cmd", settle=0.01, shell_type="auto")
    res = await runner.run("whoami", timeout=2)
    assert res.timed_out is False
    assert res.exit_code == 2
    assert res.output == "desktop\\alice"
    assert "%ERRORLEVEL%" in bus.sent[1]
    assert ";" not in bus.sent[1]


@pytest.mark.asyncio
async def test_foothold_runner_detects_powershell_and_strips_echo():
    pivot._SHELL_TYPES.pop("sh-ps", None)

    def handle(data: str) -> str:
        if ":$?:%ERRORLEVEL%" in data:
            probe = re.search(r"echo (RC[0-9a-f]+):", data).group(1)
            return f"{probe}:True:%ERRORLEVEL%\r\n"
        marker = re.search(r'Write-Output "(RC[0-9a-f]+):\$_rc"', data).group(1)
        return (
            f'PS C:\\> $global:LASTEXITCODE = $null; whoami; Write-Output "{marker}:$_rc"\r\n'
            f"desktop\\bob\r\n{marker}:0\r\nPS C:\\>"
        )

    bus = _FakeBus(handle)
    runner = pivot.FootholdRunner(bus, "sh-ps", settle=0.01, shell_type="auto")
    res = await runner.run("whoami", timeout=2)
    assert res.timed_out is False
    assert res.exit_code == 0
    assert res.output == "desktop\\bob"
    assert "$_ok = $?" in bus.sent[1]
    assert "$LASTEXITCODE" in bus.sent[1]


@pytest.mark.asyncio
async def test_foothold_runner_caches_detected_shell_per_id():
    pivot._SHELL_TYPES.pop("sh-posix-cache", None)

    def handle(data: str) -> str:
        if ":$?:%ERRORLEVEL%" in data:
            probe = re.search(r"echo (RC[0-9a-f]+):", data).group(1)
            return f"{probe}:0:%ERRORLEVEL%\n"
        marker = re.search(r"echo (RC[0-9a-f]+):\$\?", data).group(1)
        return f"ok\n{marker}:0\n"

    bus = _FakeBus(handle)
    runner = pivot.FootholdRunner(bus, "sh-posix-cache", settle=0.01, shell_type="auto")
    first = await runner.run("echo ok", timeout=2)
    second = await runner.run("echo ok", timeout=2)
    assert first.exit_code == 0 and second.exit_code == 0
    assert len(bus.sent) == 3  # 1 probe + 2 commands
    assert shell_input_channel("sh-posix-cache").startswith("shellin:")


@pytest.mark.asyncio
async def test_detect_shell_does_not_cache_timeout_fallback():
    pivot._SHELL_TYPES.pop("sh-timeout", None)
    calls = 0

    def handle(data: str) -> str | None:
        nonlocal calls
        calls += 1
        if calls == 1:
            return None
        probe = re.search(r"echo (RC[0-9a-f]+):", data).group(1)
        return f"{probe}:$?:0\r\n"

    bus = _FakeBus(handle)
    runner = pivot.FootholdRunner(bus, "sh-timeout", settle=0.01, shell_type="auto")
    assert await runner.detect_shell(timeout=0.05) == "posix"
    assert "sh-timeout" not in pivot._SHELL_TYPES
    assert await runner.detect_shell(timeout=1.0) == "cmd"
    assert pivot._SHELL_TYPES["sh-timeout"] == "cmd"
    assert calls == 2


@pytest.mark.asyncio
async def test_detect_shell_cancels_reader_on_publish_error():
    pivot._SHELL_TYPES.pop("sh-pub-err", None)
    state = {"active": 0, "entered": False}

    class _FailingBus:
        async def subscribe(self, channel: str):
            state["entered"] = True
            state["active"] += 1
            try:
                while True:
                    await asyncio.sleep(10)
                    yield ""
            finally:
                state["active"] -= 1

        async def publish(self, channel: str, data: str) -> None:
            raise RuntimeError("bus down")

    runner = pivot.FootholdRunner(_FailingBus(), "sh-pub-err", settle=0.01, shell_type="auto")
    with pytest.raises(RuntimeError, match="bus down"):
        await runner.detect_shell(timeout=1.0)
    assert state["entered"] is True
    assert state["active"] == 0


def test_strip_marker_handles_long_marker_free_line():
    long_line = "a" * 20000
    assert pivot._strip_marker(f"{long_line}\nRCabcdef123456:0\n", "RCabcdef123456") == long_line


def test_strip_marker_drops_a_wrapped_posix_echo():
    text = "$ cat /etc/very-long-pa \rth; echo RCabc:$?\r\n$ cat /etc/very-long-path; echo RCabc:$?\r\nroot\r\nRCabc:0\r\n$ "
    assert pivot._strip_marker(text, "RCabc") == "root"


def test_strip_marker_keeps_a_powershell_error_that_quotes_the_command():
    text = ("nosuch : The term 'nosuch' is not recognized\r\nAt line:1 char:31\r\n"
            '+ nosuch; $_ok = $?; Write-Output "RCabc:$_rc"\r\n    + CategoryInfo : ObjectNotFound\r\nRCabc:1\r\n')
    out = pivot._strip_marker(text, "RCabc")
    assert out.startswith("nosuch : The term") and out.endswith("ObjectNotFound") and "RCabc" not in out


def test_format_command_powershell_prioritizes_final_cmdlet_status():
    cmd = pivot._format_command("cmd /c exit 1; Write-Output ok", "RC1", "powershell")
    assert "$_ok = $?" in cmd
    assert "if ($_ok)" in cmd
    assert cmd.index("$_ok = $?") < cmd.index("elseif ($LASTEXITCODE")


def test_format_command_cmd_resets_the_status_before_the_command():
    assert pivot._format_command("echo hi", "RC1", "cmd") == "(call ) & echo hi\necho RC1:%ERRORLEVEL%\n"


def test_format_command_powershell_keeps_the_sentinel_out_of_a_comment():
    cmd = pivot._format_command("Write-Output 'it\u2019s ok' # note\nGet-Date", "RC1", "powershell")
    assert cmd.count("\n") == 1 and cmd.endswith('Write-Output "RC1:$_rc"\n')
    assert "('Write-Output ''it\u2019\u2019s ok'' # note', 'Get-Date', '$_ok = $?') -join \"`n\"" in cmd


@pytest.mark.asyncio
async def test_a_late_probe_answer_is_not_shown_as_command_output():
    pivot._SHELL_TYPES.pop("sh-late", None)
    probe = ""

    def handle(data: str) -> str | None:
        nonlocal probe
        if ":$?:%ERRORLEVEL%" in data:
            probe = re.search(r"echo (RC[0-9a-f]+):", data).group(1)
            return None
        marker = re.search(r"echo (RC[0-9a-f]+):\$\?", data).group(1)
        return f"{probe}:0:%ERRORLEVEL%\nroot\n{marker}:0\n"

    runner = pivot.FootholdRunner(_FakeBus(handle), "sh-late", settle=0.01, shell_type="auto")
    res = await runner.run("whoami", timeout=0.3)
    assert (res.output, res.exit_code) == ("root", 0)


@pytest.mark.asyncio
async def test_a_shell_that_timed_out_is_probed_again(monkeypatch):
    monkeypatch.setitem(pivot._SHELL_TYPES, "sh-nested", "cmd")

    def handle(data: str) -> str | None:
        if ":$?:%ERRORLEVEL%" in data:
            probe = re.search(r"echo (RC[0-9a-f]+):", data).group(1)
            return f"{probe}:True:%ERRORLEVEL%\r\n"
        found = re.search(r'Write-Output "(RC[0-9a-f]+):\$_rc"', data)
        return f"ok\r\n{found.group(1)}:0\r\n" if found else None

    runner = pivot.FootholdRunner(_FakeBus(handle), "sh-nested", settle=0.01, shell_type="auto")
    assert (await runner.run("powershell", timeout=0.05)).timed_out
    res = await runner.run("whoami", timeout=2)
    assert (res.output, res.exit_code) == ("ok", 0)
    assert pivot._SHELL_TYPES["sh-nested"] == "powershell" and "sh-nested" not in pivot._RECHECK


def test_cmd_output_that_contains_the_sent_line_is_kept():
    runner = pivot.FootholdRunner(_FakeBus(lambda _data: None), "sh-quiet")
    text = "header\r\n(call ) & type x.bat\r\nfooter\r\nRCabc:0\r\n"
    assert runner._clean(text, "type x.bat", "RCabc", "cmd") == "header\r\n(call ) & type x.bat\r\nfooter"
