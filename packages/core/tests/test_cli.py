from __future__ import annotations

from pathlib import Path

import pytest
from redcell_core import cli
from typer.testing import CliRunner

CORE_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict]]:
    seen: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(cli.subprocess, "run", lambda args, **kw: seen.append((args, kw)))
    return seen


def test_db_current_asks_alembic_in_the_core_folder(calls):
    result = CliRunner().invoke(cli.app, ["db", "current"])
    assert result.exit_code == 0, result.output
    assert calls == [(["alembic", "current"], {"cwd": str(CORE_DIR), "check": True})]


def test_db_help_describes_every_command():
    result = CliRunner().invoke(cli.app, ["db", "--help"])
    assert result.exit_code == 0, result.output
    for text in ("newest version", "earlier migration", "database is on"):
        assert text in result.output
