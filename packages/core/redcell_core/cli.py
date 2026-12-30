"""REDCELL admin CLI:  uv run rc <command>"""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import typer

from . import seed

app = typer.Typer(help="REDCELL admin CLI", no_args_is_help=True)
db_app = typer.Typer(help="Database migrations")
app.add_typer(db_app, name="db")
knowledge_app = typer.Typer(help="Reference knowledge corpora", no_args_is_help=True)
app.add_typer(knowledge_app, name="knowledge")

_CORE_DIR = Path(__file__).resolve().parent.parent  # packages/core


@app.command("seed")
def seed_cmd(
    demo: bool = typer.Option(False, help="Also insert demo data."),
    unseed: bool = typer.Option(False, help="Wipe all app data (Postgres + SeaweedFS)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the unseed guard."),
) -> None:
    async def run() -> None:
        if unseed:
            await seed.unseed(force=yes)
            typer.echo("unseeded: Postgres app data and SeaweedFS buckets emptied")
            return
        await seed.bootstrap()
        typer.echo("bootstrapped: buckets, providers, admin, default settings")
        if demo:
            await seed.demo()
            typer.echo("demo data inserted")

    asyncio.run(run())


@db_app.command("upgrade")
def db_upgrade() -> None:
    """Migrate the database to the newest version."""
    subprocess.run(["alembic", "upgrade", "head"], cwd=str(_CORE_DIR), check=True)


@db_app.command("downgrade")
def db_downgrade(rev: str = typer.Argument("-1")) -> None:
    """Go back to an earlier migration, one step by default."""
    subprocess.run(["alembic", "downgrade", rev], cwd=str(_CORE_DIR), check=True)


@db_app.command("current")
def db_current() -> None:
    """Show the migration the database is on."""
    subprocess.run(["alembic", "current"], cwd=str(_CORE_DIR), check=True)


_CORPUS_FORMATS = ("attack", "wstg", "asvs", "jsonl")


@knowledge_app.command("ingest")
def knowledge_ingest(
    fmt: str = typer.Argument(..., metavar="FORMAT", help="One of: attack, wstg, asvs, jsonl."),
    file: Path = typer.Option(..., "--file", exists=True, dir_okay=False, readable=True,
                              help="Local corpus file to read."),
    source: str | None = typer.Option(None, help="Source label; required for jsonl."),
    license: str | None = typer.Option(None, "--license", help="License label stored on each entry."),
    no_embed: bool = typer.Option(False, "--no-embed", help="Leave the embedding to the worker."),
    limit: int | None = typer.Option(None, min=1, help="Ingest at most N records."),
) -> None:
    from . import knowledge_corpus as kc
    from .knowledge_ingest import ingest_records

    if fmt not in _CORPUS_FORMATS:
        raise typer.BadParameter(f"format must be one of: {', '.join(_CORPUS_FORMATS)}")
    if fmt == "jsonl" and not source:
        raise typer.BadParameter("--source is required for jsonl")
    text = file.read_text(encoding="utf-8-sig")
    skipped: list[int] = []
    if fmt == "jsonl":
        records = kc.load_jsonl(text, source=source, license=license, skipped=skipped)
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise typer.BadParameter(f"{file} is not valid JSON: {e}") from e
        loader, default_source, default_license = {
            "attack": (kc.load_attack, kc.ATTACK_SOURCE, kc.ATTACK_LICENSE),
            "wstg": (kc.load_wstg, kc.WSTG_SOURCE, kc.OWASP_LICENSE),
            "asvs": (kc.load_asvs, kc.ASVS_SOURCE, kc.OWASP_LICENSE),
        }[fmt]
        records = loader(data, source=source or default_source, license=license or default_license)
    if limit:
        records = records[:limit]
    typer.echo(f"parsed {len(records)} records from {file.name}")
    if skipped:
        typer.echo(f"skipped {len(skipped)} line{'s' if len(skipped) != 1 else ''}, first at line {skipped[0]}")
    if not records:
        return
    counts = asyncio.run(ingest_records(records, embed=not no_embed))
    typer.echo(" ".join(f"{k}={v}" for k, v in counts.as_dict().items()))


@knowledge_app.command("stats")
def knowledge_stats() -> None:
    from .db import session_scope
    from .repositories import memory as memory_repo

    async def run() -> list[tuple[str | None, int]]:
        async with session_scope() as s:
            return await memory_repo.count_by_source(s)

    rows = asyncio.run(run())
    if not rows:
        typer.echo("no knowledge entries")
        return
    for src, n in rows:
        typer.echo(f"{src or '(none)'}\t{n}")
