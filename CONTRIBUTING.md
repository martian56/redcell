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
- [Bun](https://bun.sh/) (required to run the frontend on the host and the root
  `package.json` scripts; Node and npm cannot install `workspace:` dependencies)
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- Docker (for Postgres, Redis, SeaweedFS and execution containers)
- PostgreSQL 15+ (runs via Docker Compose for development)
- Redis 7+ (runs via Docker Compose for development)

## Getting set up

```bash
git clone https://github.com/martian56/redcell.git
cd redcell
docker compose -f docker-compose.dev.yml up
```

That runs Postgres, Redis, SeaweedFS, the API, the worker and the web dev server
with the source mounted for hot reload, and migrates and seeds the database on
start. The app runs at http://localhost:5183 (sign in with `admin` / `admin`).
The `Makefile` wraps the common commands (`make up`, `make logs`, `make down`,
`make reset`, `make seed` for demo data). The README lists the raw
`docker compose` commands if you do not have make.

To run the apps on the host instead (needs uv and bun), start only the infra and
use `./scripts/dev.sh`, or follow "Running the apps on the host" in the README:

```bash
docker compose -f docker-compose.dev.yml up -d redis postgres seaweedfs
```

### Environment variables

Copy `.env.example` to `.env` to change anything. It is optional: the defaults
work for local development, and every variable is described in that file. Runs
execute real tools by default; set `REDCELL_RUN_MODE=sim` to replay canned
output instead. Provider API keys (OpenAI, Anthropic, etc.) are stored in the
database via the Settings page, not in env vars.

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
never touches your dev data. Bring the infra up first
(`docker compose -f docker-compose.dev.yml up -d redis postgres seaweedfs`), then
run these from the repo root:

```bash
# Backend (pytest + lint)
uv run pytest
uvx ruff@0.15.8 check .          # lint, same version as CI

# Frontend (eslint + vitest + type check + build)
bun install --frozen-lockfile
bun run lint
bun run test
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
- Confirm `ruff`, `pytest`, `lint`, `typecheck`, and `build` pass.
- If your change touches the UI, include a screenshot.

## Issue labels

- `bug` - something is broken
- `enhancement` - improvement to existing functionality
- `documentation` - documentation changes
- `good first issue` - suitable for newcomers
- `help wanted` - extra attention needed
- `security` - security-related (use private reporting for vulnerabilities)
- `tests` - adding or fixing tests
- `ci` - continuous integration and build workflows
- `docker` - container images and Docker setup

## Reporting bugs and requesting features

Use the issue templates. For anything security-sensitive, do not open a public
issue. Follow [SECURITY.md](SECURITY.md) instead.
