# Contributing to REDCELL

Thanks for your interest in REDCELL, an AI-powered penetration testing platform.
This guide covers how to set the project up, the conventions we follow, and how
to get a change merged.

REDCELL is offensive security tooling. Only run it against systems you own or are
explicitly authorized to test, and only propose features that respect that
boundary. See [SECURITY.md](SECURITY.md) and the responsible-use note in the
README.

By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Prerequisites

- Python 3.12+
- Node 20+ or [Bun](https://bun.sh/) (Bun is preferred)
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- Docker (for Postgres, Redis, SeaweedFS and execution containers)
- PostgreSQL 15+ (runs via Docker Compose for development)
- Redis 7+ (runs via Docker Compose for development)

## Getting set up

```bash
git clone https://github.com/martian56/redcell.git
cd redcell

# Infrastructure (Postgres, Redis, SeaweedFS)
docker compose -f docker-compose.dev.yml up -d

# Python deps, database, seed data
uv sync --group live
uv run rc db upgrade
uv run rc seed
cp .env.example .env

# Run the three processes in separate terminals
cd apps/api    && uv run uvicorn app.main:app --host 127.0.0.1 --port 8080
cd apps/worker && uv run arq worker.settings.WorkerSettings
cd apps/web    && bun install && bun run dev
```

The app runs at http://localhost:5183 (sign in with `admin` / `admin`). Runs
default to a safe simulation. Set `REDCELL_RUN_MODE=live` in `.env` to execute
real tools.

### Environment variables

Copy `.env.example` to `.env` and fill in the values you need. The defaults work
for local development against Docker Compose. Key variables:

- `DATABASE_URL` - PostgreSQL connection string
- `REDIS_URL` - Redis connection string
- `REDCELL_RUN_MODE` - `sim` (default) or `live`
- Provider API keys (OpenAI, Anthropic, etc.) are stored in the database via the
  Settings UI, not in env vars.

## Code style

- **Python**: type hints everywhere, small focused modules. Linted with
  [ruff](https://docs.astral.sh/ruff/) at line-length 120. Follow the patterns
  already in the codebase.
- **TypeScript/React**: strict TS, functional components, the existing store and
  hook patterns. Linted with ESLint.
- **No code comments.** The code should be self-explanatory through good naming.
  If something truly needs context that cannot be expressed in code, keep it very
  brief.
- **Writing style**: no em-dashes, no smart quotes, no marketing or AI-sounding
  phrasing. Use plain, direct language. This applies to code, UI copy, docs, and
  commit messages.

## Tests and checks

The backend suite runs against real infrastructure, isolated to throwaway
test-only resources (a `*_test` database, Redis db 15, `test-*` buckets), so it
never touches your dev data. Bring the infra up first, then:

```bash
# Backend (pytest)
uv run pytest

# Frontend (vitest + type check + build)
cd apps/web
bun vitest run
bun run typecheck
bun run build
```

CI runs all of these on every pull request. Make sure they pass locally before
opening one.

## Commits and pull requests

- Branch off `main`. Do not commit directly to `main`.
- Branch naming: `feat/`, `fix/`, `docs/`, `chore/`, `test/`
- Keep each pull request focused on one change.
- We loosely follow Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`,
  `test:`, `ci:`, `style:`).
- In the pull request, say what changed and why, and link any related issue.
- Confirm `pytest`, `typecheck`, and `build` pass.
- If your change touches the UI, include a screenshot.

## Issue labels

- `bug` - something is broken
- `feature` - new functionality
- `enhancement` - improvement to existing functionality
- `docs` - documentation changes
- `good first issue` - suitable for newcomers
- `help wanted` - extra attention needed
- `security` - security-related (use private reporting for vulnerabilities)

## Reporting bugs and requesting features

Use the issue templates. For anything security-sensitive, do not open a public
issue. Follow [SECURITY.md](SECURITY.md) instead.
