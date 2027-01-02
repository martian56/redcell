import json

import pytest
from redcell_core.engine import pivot
from redcell_core.engine.execution import ExecResult
from redcell_core.engine.run import pivoting
from redcell_core.engine.run.support import OUTPUT_MAX, clip_output
from redcell_core.engine.runner import LiveRunner

LONG = "\n".join(f"line {i} of the scan" for i in range(1000)) + "\nlast line: root password found"


class FileBackend:
    kind = "local-docker"

    def __init__(self, broken=False):
        self.files = {}
        self.writes = 0
        self.broken = broken

    async def stage_file(self, path, data):
        if self.broken:
            raise RuntimeError("disk full")
        self.writes += 1
        self.files[path] = data

    async def file_exists(self, path):
        return path in self.files


async def _nothing(*a, **k):
    return None


async def _run_tools(monkeypatch, r, calls):
    seen = []
    replies = [[call] for call in calls]

    async def complete(messages, tools, source="orchestrator"):
        seen[:] = messages
        if replies:
            return {"content": "", "tool_calls": replies.pop(0)}
        return {"content": "done", "tool_calls": []}

    async def preamble(*a, **k):
        return []

    async def not_stopped():
        return False

    class NoDb:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr("redcell_core.engine.run.executor.session_scope", NoDb)
    monkeypatch.setattr("redcell_core.engine.run.executor.agents_repo.update", _nothing)
    for name in ("_event", "_gate", "_decision_open", "_decision_close", "_command_scope_block",
                 "_record_coverage_for_command", "_record_coverage_for_url", "_track_uploads",
                 "_capture_traffic", "_governor_acquire", "_foothold_block", "_intercept_tool"):
        monkeypatch.setattr(r, name, _nothing)
    monkeypatch.setattr(r, "_complete", complete)
    monkeypatch.setattr(r, "_executor_preamble", preamble)
    monkeypatch.setattr(r, "_stopped", not_stopped)
    await r._delegate_steps("web", "scan", 6, None, "agent", "shell", None)
    return [m["content"] for m in seen if m.get("role") == "tool"]


def _runner(broken=False):
    r = LiveRunner(object(), "run-output")
    r.session_id = "ses-output"
    r.backend = FileBackend(broken)
    return r


def _call(name, cid="c1", **args):
    return {"id": cid, "name": name, "arguments": json.dumps(args)}


def _exec_returns(monkeypatch, r, output):
    async def fake_exec(command, on_output=None):
        return ExecResult(exit_code=0, output=output)

    monkeypatch.setattr(r, "_exec", fake_exec)


@pytest.mark.asyncio
async def test_long_command_output_keeps_both_ends_and_names_the_saved_file(monkeypatch):
    r = _runner()
    _exec_returns(monkeypatch, r, LONG)
    [content] = await _run_tools(monkeypatch, r, [_call("run_command", command="linpeas.sh")])
    [(path, data)] = r.backend.files.items()
    assert "line 0 of the scan" in content and "last line: root password found" in content
    assert "characters omitted" in content
    assert data.decode() == LONG
    framed, _, notice = content.partition("[REDCELL:/UNTRUSTED")
    assert path in notice and path not in framed


@pytest.mark.asyncio
async def test_short_command_output_is_unchanged(monkeypatch):
    r = _runner()
    _exec_returns(monkeypatch, r, "uid=0(root)")
    [content] = await _run_tools(monkeypatch, r, [_call("run_command", command="id")])
    assert content == r._wrap_untrusted("uid=0(root)")
    assert r.backend.files == {}


@pytest.mark.asyncio
async def test_repeated_long_output_points_to_the_file_saved_the_first_time(monkeypatch):
    r = _runner()
    _exec_returns(monkeypatch, r, LONG)
    _, second = await _run_tools(monkeypatch, r, [
        _call("run_command", "c1", command="cat big"), _call("run_command", "c2", command="cat ./big")])
    assert "identical to the output" in second
    assert next(iter(r.backend.files)) in second and r.backend.writes == 1


@pytest.mark.asyncio
async def test_a_failed_save_is_admitted_and_no_path_is_given(monkeypatch):
    r = _runner(broken=True)
    _exec_returns(monkeypatch, r, LONG)
    [content] = await _run_tools(monkeypatch, r, [_call("run_command", command="linpeas.sh")])
    assert "characters omitted" in content and "could not be saved" in content
    assert "/tmp/" not in content


@pytest.mark.asyncio
@pytest.mark.parametrize("tool, method", [("web_discover", "_dispatch_toolset"), ("mobile", "_mobile")])
async def test_long_structured_results_are_marked_and_saved(monkeypatch, tool, method):
    r = _runner()
    result = {"ok": True, "results": [{"url": f"http://t/{i}", "status": 200} for i in range(300)]}

    async def fake(*a):
        return result

    monkeypatch.setattr(r, method, fake)
    [content] = await _run_tools(monkeypatch, r, [_call(tool, url="http://t/", action="shell")])
    [(path, data)] = r.backend.files.items()
    assert "http://t/299" in content and "characters omitted" in content and path in content
    assert json.loads(data) == result and len(data.splitlines()) > 300


@pytest.mark.asyncio
async def test_long_foothold_output_is_marked_and_keeps_its_exit_code(monkeypatch):
    r = _runner()

    class Shell:
        session_id, kind, status = "ses-output", "reverse", "running"
        remote_addr, host, label = "10.0.0.9:51234", "", "revsh 10.0.0.9:51234"

    class Foothold:
        def __init__(self, bus, shell_id, *, shell_type):
            pass

        async def run(self, command, *, timeout=30.0):
            return pivot.FootholdResult(LONG, 3)

    class NoDb:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    async def get(s, shell_id):
        return Shell()

    monkeypatch.setattr(pivoting, "session_scope", NoDb)
    monkeypatch.setattr(pivoting.shells_repo, "get", get)
    monkeypatch.setattr(pivoting.pivot, "FootholdRunner", Foothold)
    monkeypatch.setattr(r, "_advance_phase", _nothing)
    [content] = await _run_tools(monkeypatch, r, [_call("shell_exec", shellId="sh1", command="cat /etc/x")])
    res = json.loads(content.splitlines()[1])
    [(path, data)] = r.backend.files.items()
    assert res["exitCode"] == 3 and path in res["note"] and data.decode() == LONG
    assert "last line: root password found" in res["output"] and "characters omitted" in res["output"]


def test_clip_output_counts_what_it_drops_and_cuts_between_lines():
    shown, omitted = clip_output(LONG)
    head, tail = shown.split(f"\n[... {omitted} characters omitted ...]\n")
    assert len(head) + len(tail) + omitted == len(LONG)
    assert len(head) + len(tail) <= OUTPUT_MAX
    assert all(line in LONG.splitlines() for line in [*head.splitlines(), *tail.splitlines()])


def test_clip_output_leaves_text_at_the_limit_alone():
    assert clip_output("x" * OUTPUT_MAX) == ("x" * OUTPUT_MAX, 0)
    shown, omitted = clip_output("x" * (OUTPUT_MAX + 500))
    assert omitted == 500 and shown.count("x") == OUTPUT_MAX
