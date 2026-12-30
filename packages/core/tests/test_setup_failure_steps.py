"""The activity entry and the chat message about a loading error do not depend on each other."""

import pytest
from redcell_core.engine.runner import LiveRunner


@pytest.mark.parametrize("broken", ["_event", "_message_operator"])
async def test_one_failing_step_does_not_skip_the_other(monkeypatch, broken):
    tried = []

    def step(name):
        async def run(*args):
            tried.append(name)
            if name == broken:
                raise ConnectionError("redis is away")
        return run

    runner = LiveRunner(None, "run-1")
    for name in ("_event", "_message_operator"):
        monkeypatch.setattr(runner, name, step(name))
    note = await runner._report_failure(RuntimeError("bad target"))
    assert tried == ["_event", "_message_operator"]
    assert note == "The run could not start: bad target"
