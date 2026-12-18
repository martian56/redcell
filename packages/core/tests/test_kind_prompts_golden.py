from __future__ import annotations

import sys
from pathlib import Path

import pytest
from redcell_core.engine.engagement import MODES
from redcell_core.engine.kinds import KINDS, OrchestratorContext, get_kind

GOLDEN = Path(__file__).parent / "golden" / "kinds"

CONTEXTS = {
    "rich": dict(
        goal="Assess the target and capture the flag",
        scope=["*.acme.thm", "10.10.10.5"],
        targets=["http://app.acme.thm", "10.10.10.5"],
        roe="no DoS, business hours only",
        brief="focus on the auth flow",
        instruction="this run: try IDOR on /api/users",
        files=["challenge.bin", "app.apk"],
        source="https://github.com/acme/app",
    ),
    "minimal": dict(goal="G", scope=[], targets=[]),
}


def _cases() -> list[tuple[str, str]]:
    cases = []
    for kind in KINDS:
        cases.append((f"{kind}.executor.txt", get_kind(kind).executor_system("recon-1", "map the surface")))
        for ctx_name, ctx in CONTEXTS.items():
            for mode in MODES:
                prompt = get_kind(kind).orchestrator_system(OrchestratorContext(**ctx, mode=mode))
                cases.append((f"{kind}.orchestrator.{ctx_name}.{mode}.txt", prompt))
    return cases


def _read(name: str) -> str:
    return (GOLDEN / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(("name", "prompt"), _cases(), ids=lambda v: v if v.endswith(".txt") else "")
def test_prompt_matches_golden(name, prompt):
    assert prompt == _read(name)


def test_every_golden_file_is_checked():
    assert {name for name, _ in _cases()} == {p.name for p in GOLDEN.glob("*.txt")}


def write_goldens() -> None:
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for name, prompt in _cases():
        (GOLDEN / name).write_text(prompt, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write_goldens()
    sys.stdout.write(f"wrote {len(_cases())} golden prompts to {GOLDEN}\n")
