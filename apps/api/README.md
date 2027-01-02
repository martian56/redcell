# REDCELL platform

Red-team platform backend. Postgres holds state, Redis carries pub/sub plus the
job queue and cache, SeaweedFS stores files, and a separate arq worker runs the
agents. The API stays thin: it serves REST and WebSockets and enqueues runs.

- `packages/core` (`redcell_core`): shared library. Config, db (async
  SQLAlchemy 2.0), models, schemas, repositories, storage (SeaweedFS), bus (Redis),
  crypto (Fernet), the engine (LangGraph runner, sim, execution, listeners,
  reporting), the `rc` CLI, and Alembic migrations.
- `apps/api`: FastAPI. Routers go through repositories and enqueue worker jobs.
- `apps/worker`: arq worker. Runs the engine (sim or live) and publishes live
  output onto Redis.

## Run modes

- **live** (default): the LangGraph engine runs real agents through LiteLLM,
  executes commands (Kali container or SSH VPS), and catches reverse shells.
  Needs `uv sync --group live` and provider keys in Settings.
- **sim** (`REDCELL_RUN_MODE=sim`): the simulator publishes real events, chat
  questions, and shell output. No provider keys, Docker, or target needed.

Both publish onto the same channels (`events:{runId}`, `chat:{runId}`,
`shell:{shellId}`), so the UI is identical either way.

## Dev quick start

```bash
# 1. infrastructure (from repo root, infra only)
docker compose -f docker-compose.dev.yml up -d redis postgres seaweedfs

# 2. Python deps (uv workspace, shared .venv at repo root)
uv sync --group live                                 # omit --group live for sim-only

# 3. database + seed
uv run rc db upgrade                                 # apply migrations
uv run rc seed --demo                                # admin + providers + demo data
#   rc seed            bootstrap only (buckets, providers, admin, settings)
#   rc seed --unseed   wipe Postgres app data + empty object-storage buckets

# 4. point the web app at the API (fresh checkouts default to mock mode). Warning: this overwrites an existing apps/web/.env, so back up local settings first.
cat > apps/web/.env <<'EOF'
VITE_API_MODE=http
VITE_API_BASE_URL=http://localhost:8080/api/v1
VITE_WS_URL=ws://localhost:8080/api/v1/ws
EOF

# 5. run the three processes (separate terminals)
cd apps/api    && uv run uvicorn app.main:app --host 0.0.0.0 --port 8080
cd apps/worker && uv run arq worker.settings.WorkerSettings
bun dev                                              # frontend on :5183
```

Open http://localhost:5183 and sign in with `admin` / `admin`. Health check:
`curl http://localhost:8080/health`.

## Configuration (env, `REDCELL_` prefix)

| Var | Default | Notes |
| --- | --- | --- |
| `REDCELL_ENV` | `dev` | `unseed` is guarded outside dev |
| `REDCELL_DATABASE_URL` | `postgresql+asyncpg://redcell:redcell@localhost:5432/redcell` | |
| `REDCELL_DATABASE_PASSWORD_FILE` | | used when the URL has no password or the default one |
| `REDCELL_REDIS_URL` | `redis://localhost:6379/0` | pub/sub + arq + cache |
| `REDCELL_REDIS_PASSWORD_FILE` | | used when the URL has no password |
| `REDCELL_RUN_MODE` | `live` | `live` or `sim` |
| `REDCELL_S3_ENDPOINT` / `_ACCESS_KEY` / `_SECRET_KEY` | localhost:8333 / redcelldev | SeaweedFS / S3 (`_ACCESS_KEY_FILE` / `_SECRET_KEY_FILE` also supported) |
| `REDCELL_SECRET_KEY` | dev Fernet key | encrypts stored SSH/proxy creds; set a real one in prod |
| `REDCELL_JWT_SECRET` | dev value | set 32+ bytes in prod |
| `REDCELL_ADMIN_USERNAME` / `_PASSWORD` | admin / admin | seeded admin |
| `REDCELL_CORS_ORIGINS` | `http://localhost:5183` | comma-separated; these origins and the API's own may also open WebSockets |
| `REDCELL_DEFAULT_PLUGINS` | `martian56/redcell-skills` | comma-separated `owner/repo[@ref]`, installed once on first start; empty installs none |
| `REDCELL_GITHUB_TOKEN` | empty | optional; raises GitHub's rate limit for plugin lookups that need its API |

## Tests

```bash
uv run pytest        # repos, storage vs SeaweedFS, engine, worker, API smoke, seed
```

## Files and reports

- Upload (API-proxied): `POST /sessions/{id}/files`. Download: `GET /files/{id}`
  streams the file through the API.
- Buckets: `uploads`, `loot`, `reports`, `public` (env-overridable).
- Reports: `POST /sessions/{id}/reports` enqueues generation. The worker writes a
  PDF plus JSON and SARIF to the `reports` bucket and the API serves them back.
