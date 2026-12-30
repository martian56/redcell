#!/usr/bin/env bash
# One-command dev bootstrap: bring up infra, install deps, migrate and seed the
# database, then run the api, worker, and web together. Re-running is safe; the
# slow first run caches deps so later runs reach a running UI in well under a
# couple of minutes.
set -euo pipefail
cd "$(dirname "$0")/.."

need() {
  command -v "$1" >/dev/null 2>&1 || { echo "missing required tool: $1 ($2)" >&2; exit 1; }
}
need docker "https://docs.docker.com/get-docker/"
need uv "https://docs.astral.sh/uv/"
need bun "https://bun.sh/"

echo "==> infrastructure (postgres, redis, seaweedfs)"
docker compose -f docker-compose.dev.yml up -d redis postgres seaweedfs

echo "==> python dependencies"
uv sync --group live

echo "==> database schema and seed data"
uv run rc db upgrade
uv run rc seed || echo "    seed skipped (data already present)"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "==> wrote .env from .env.example"
fi

if [ ! -f apps/web/.env ]; then
  sed 's/^VITE_API_MODE=.*/VITE_API_MODE=http/' apps/web/.env.example > apps/web/.env
  echo "==> wrote apps/web/.env, so the web app uses the API"
elif ! grep -qE '^[[:space:]]*VITE_API_MODE[[:space:]]*=[[:space:]]*["'\'']?http' apps/web/.env; then
  echo "==> apps/web/.env does not set VITE_API_MODE=http, so the web app shows demo data and does not use the API"
fi

echo "==> web dependencies"
(cd apps/web && bun install)

echo
echo "==> starting api (127.0.0.1:8080), worker, and web (127.0.0.1:5183)"
echo "    open http://localhost:5183 and sign in with admin / admin"
echo "    press Ctrl-C to stop all three"
echo
exec uvx honcho start
