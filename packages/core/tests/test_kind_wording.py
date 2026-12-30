"""A code review is worded as a review in the tools, the phase events and the answers to the model (issue #563)."""

from typing import Any

import pytest
from redcell_core.engine.kinds import KINDS, get_kind
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.tools import ORCHESTRATOR_TOOLS
from redcell_core.repositories import runs as runs_repo


def _tool(tools: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(t["function"] for t in tools if t["function"]["name"] == name)


def _runner(kind: str) -> LiveRunner:
    r = LiveRunner(object(), "run-wording")
    r.kind = kind
    r._kindspec = get_kind(kind)
    return r


def test_code_review_tools_do_not_mention_attacks() -> None:
    tools = _runner("code")._orchestrator_tools(ORCHESTRATOR_TOOLS)
    phase = _tool(tools, "set_phase")
    assert phase["parameters"]["properties"]["phase"]["enum"] == ["Mapping", "Review", "Reporting"]
    assert "xploit" not in str(phase)
    delegate = _tool(tools, "delegate")
    assert "web-exploit" not in str(delegate)
    assert "'code-review'" in delegate["parameters"]["properties"]["agent"]["description"]


def test_other_kinds_keep_the_shared_tools() -> None:
    before = str(ORCHESTRATOR_TOOLS)
    get_kind("code").orchestrator_tools(ORCHESTRATOR_TOOLS)
    assert str(ORCHESTRATOR_TOOLS) == before
    for kind in KINDS.values():
        if kind.id != "code":
            assert kind.orchestrator_tools(ORCHESTRATOR_TOOLS) == ORCHESTRATOR_TOOLS


def test_phase_names_map_to_stored_phases() -> None:
    for kind in KINDS.values():
        for stored, shown in kind.phase_names:
            assert stored in runs_repo.PHASES
            assert kind.shown_phase(stored) == shown
            assert kind.shown_phase(kind.stored_phase(shown)) == shown
    assert get_kind("code").stored_phase("Review") == "Exploitation"
    assert get_kind("network").stored_phase("Exploitation") == "Exploitation"


@pytest.mark.asyncio
@pytest.mark.parametrize(("kind", "asked", "stored"), [
    ("code", "Review", "Exploitation"),
    ("code", "Reporting", "Reporting"),
    ("network", "Exploitation", "Exploitation"),
])
async def test_set_phase_stores_the_shared_name_and_answers_with_the_shown_one(
        monkeypatch: pytest.MonkeyPatch, kind: str, asked: str, stored: str) -> None:
    r = _runner(kind)
    seen: list[str] = []

    async def advance(phase: str) -> str:
        seen.append(phase)
        return phase

    monkeypatch.setattr(r, "_advance_phase", advance)
    assert await r._dispatch("set_phase", {"phase": asked}) == {"phase": asked}
    assert seen == [stored]


@pytest.mark.asyncio
async def test_an_older_code_run_left_in_post_exploitation_reads_as_review(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _runner("code")

    async def advance(phase: str) -> str:
        return "Post-Exploitation"

    monkeypatch.setattr(r, "_advance_phase", advance)
    assert await r._dispatch("set_phase", {"phase": "Review"}) == {"phase": "Review"}
