<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/redcell-logo-dark.svg">
    <img src="docs/redcell-logo.svg" alt="REDCELL" width="420">
  </picture>
</p>

<p align="center">
  <b>AI agents that run a penetration test end to end and write the report.</b>
</p>

<p align="center">
  <a href="https://github.com/martian56/redcell/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/martian56/redcell/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/UI-React%20%2B%20Vite-61DAFB?logo=react&logoColor=black">
  <img alt="Postgres" src="https://img.shields.io/badge/db-PostgreSQL-4169E1?logo=postgresql&logoColor=white">
  <img alt="Redis" src="https://img.shields.io/badge/bus-Redis-DC382D?logo=redis&logoColor=white">
  <img alt="LiteLLM" src="https://img.shields.io/badge/models-provider--agnostic-c8102e">
</p>

<p align="center">
  <img src="images/demo.gif" alt="A finished REDCELL run: the chat with the orchestrator, then the activity feed, agents, findings, plan, attack surface and proxy panels opened beside it one at a time." width="100%">
</p>

<table>
  <tr>
    <td width="50%"><img src="images/chat.png" alt="The chat with the orchestrator on the left and the live activity feed on the right."><br><sub><b>Chat and activity</b>: talk to the orchestrator and watch each step the agents take.</sub></td>
    <td width="50%"><img src="images/console.png" alt="The chat beside the findings table and the orchestrator's task plan."><br><sub><b>Findings and plan</b>: what was found, and the task list the orchestrator keeps.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="images/overview.png" alt="Overview page with session counts, open findings by severity, a findings chart and recent sessions."><br><sub><b>Overview</b>: sessions and open findings across every engagement.</sub></td>
    <td width="50%"><img src="images/playbooks.png" alt="Playbooks page listing the built-in technique playbooks with a switch for each and a detail view."><br><sub><b>Playbooks</b>: the technique guides executors load, which you can edit or turn off.</sub></td>
  </tr>
</table>

> [!WARNING]
> REDCELL is provided for education, research, and legal, authorized security testing only. Use it only to test systems you own or have explicit written permission to test, and only within an agreed scope. Unauthorized access to or interference with computer systems is a crime in Azerbaijan (Criminal Code articles 271 to 273) and under the laws of most other countries. How you use it, and staying within the law, is entirely your responsibility.

---
<a href="https://www.star-history.com/?repos=martian56%2Fredcell&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=martian56/redcell&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=martian56/redcell&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=martian56/redcell&type=date&legend=top-left" />
 </picture>
</a>

## What it is

REDCELL runs a team of LLM agents through a pentest. An orchestrator plans the engagement and hands objectives to executor agents, which run real tools inside a Kali container and report back. You watch and steer the run from an operator console: a chat that drives the orchestrator, a live agent graph and activity feed, a live view of the browser the agent drives, a terminal on any reverse shell the agent catches, and a report to hand over when the work is done.

Models are pluggable through LiteLLM, so you can point it at OpenAI, Anthropic, Google, GLM, DeepSeek, Kimi, a local Ollama, or anything else it supports. Every run checkpoints as it goes, so a crash or a restart picks up where it left off.

## Features

- **Multi-agent engine.** A LangGraph plan/act loop. The orchestrator delegates objectives to executor agents that run shell tools and record findings, loot, and hosts as they work.
- **Structured tools.** Dedicated tools for nmap, nuclei, directory and vhost discovery, and Metasploit. Each parses its own output into the attack surface or findings, so a scan records what it found without the agent retyping it. A Metasploit exploit can hand its session to a REDCELL listener, so the shell survives after msfconsole exits.
- **Real execution, local or remote.** Tools run in a Kali container over `docker exec`. Pick localhost or a saved server per session; a remote server runs the same container over SSH with host networking.
- **Agent browser.** For login flows and JavaScript-heavy apps that shell tools cannot reach, an agent drives a real Chromium in the Kali container. It reads response headers, cookie flags, storage and the request log as well as the page. You watch it live and can take control to click through a step yourself.
- **Reverse shells.** An agent opens a listener, catches the shell, and gives you an interactive terminal on it. You can also open your own terminals and run commands yourself.
- **Network pivoting.** Route tool traffic through a caught reverse shell to reach hosts that are only visible from the compromised machine. A chisel reverse SOCKS tunnel carries it, and nmap runs through the tunnel automatically.
- **Plan in the chat.** A new session opens on its chat. Say what you are testing and the orchestrator, in a planning state, does light footprinting of the hosts you named (DNS, WHOIS, certificate logs, a look at your URLs and the common web ports), then fills in the session settings and shows them as a card you can edit in place. Nothing beyond that runs until you press Start run or confirm its start card. The same settings live in the Session settings panel at any time.
- **Images, files and voice in the chat.** Attach screenshots, PDFs and files, or send a voice message. The run's model reads them itself when it can; otherwise a helper model from a provider you have a key for reads them and passes on what it found. The agent shows you what it finds the same way: browser screenshots, images and files from the target, dumps it saved.
- **Chat drives the run.** The orchestrator is in the chat. Ask it what it is doing and it answers while the executors keep working, steer it and it changes course, and when the run ends it leaves a summary. A session keeps one continuous thread across its runs.
- **Limits the agent cannot talk its way past.** Write "read-only" or "no exploitation" in the run instruction or the rules of engagement and the run is held to it at the tool gate, not only in the prompt. Blocked actions are logged, and only you can lift the limit.
- **A plan you can read.** The orchestrator keeps a task list, updates it as it goes, and carries unfinished tasks into the next run of the session.
- **Playbooks.** Executors load technique playbooks that match their task. Eleven are built in; you can edit them, add your own or turn any off.
- **Code-scan sessions.** Point a session at a public git repo or a local folder for a source-code security review, with findings mapped back to file and line.
- **Per-session config.** Set the execution server, the model, and an optional egress proxy or VPN per session, in the planning card or the Session settings panel. Servers and proxies come with a real connection test so you know they work before you rely on them. With an HTTP egress proxy, plain `http://` requests are sent in absolute form and other traffic uses CONNECT. When IP or CIDR address exclusions are active, plain HTTP stays on CONNECT instead, so proxies that restrict CONNECT to port 443 will not load plain `http://` targets with address exclusions enabled.
- **Findings triage.** Verify or dismiss findings and merge duplicates the agent recorded twice. You can also add findings manually, edit existing ones, and view each finding's change history; findings can also be marked inconclusive, fixed, or accepted risk. The report leaves out the dismissed ones and marks the verified ones.
- **Reports.** Export a PDF plus JSON and SARIF. The write-up is generated by the session's model and cleaned up to read like a person wrote it, with an executive summary, methodology, findings, and remediation in priority order.
- **Live console.** The activity feed, terminals, and the agent's browser stream over WebSockets; the agent graph, findings, loot, attack surface, listeners, and proxy history refresh on a short poll. All of it updates live as the run works.
- **Notifications.** In-app toasts, plus browser notifications when the tab is in the background so a question from the agent or a caught shell does not sit unseen.

## Architecture

```mermaid
flowchart LR
  UI["Operator console<br/>React + Vite"] -->|REST + WebSocket| API["FastAPI"]
  API --> PG[(PostgreSQL)]
  API --> RS[(Redis<br/>pub/sub + queue)]
  API --> S3[(SeaweedFS<br/>files & reports)]
  RS --> W["Worker (arq)"]
  W --> ENG["Engine<br/>LangGraph + LiteLLM"]
  ENG -->|docker exec| KALI["Kali container<br/>local or remote over SSH"]
  KALI --> TGT["Targets"]
  W -->|events / chat / shell| RS
  RS -->|stream| API
```

The API does not run agents. It queues a run, the worker executes it, and the worker publishes output onto Redis channels that the API relays to the browser over WebSockets.

## Stack

Python 3.12, FastAPI, async SQLAlchemy + asyncpg, Alembic, arq, LangGraph, LiteLLM, ReportLab, PostgreSQL, Redis, SeaweedFS, asyncssh. Frontend: React 19, Vite, TypeScript, Tailwind, TanStack Query, xterm. Tooling: uv for Python, bun for the frontend.

## Quickstart

You need Docker (Docker Desktop on macOS and Windows). Then, from the repo root:

```bash
docker compose -f docker-compose.dev.yml up
```

This starts Postgres, Redis, SeaweedFS, the API, the worker and the web dev server. On first start it installs the Python and web dependencies into Docker volumes, runs the migrations and `rc seed` (buckets, provider catalog, admin user), so the first run takes a few minutes. Later runs are quick.

Open http://localhost:5183 and sign in as `admin` / `admin`. That account is created by the first seed. To use other credentials, set `REDCELL_ADMIN_USERNAME` and `REDCELL_ADMIN_PASSWORD` in `.env` before the first start (see `.env.example`); changing them later does not touch an existing account.

The source is mounted into the containers. Edits to `apps/api`, `apps/worker`, `packages/core` and `apps/web` reload on their own.

With make (Linux, macOS, or Windows with make installed):

| Command | What it does |
| --- | --- |
| `make up` | start the stack in the background |
| `make logs` | follow the logs (`make logs s=api` for one service) |
| `make ps` | show service status |
| `make down` | stop the stack, keep the data |
| `make migrate` | install deps, run migrations and the bootstrap seed again |
| `make seed` | add the demo data (ACME, Globex, Initech) to a fresh database |
| `make reset` | stop the stack and delete its volumes (database, files, deps) |

Without make, the same commands are:

```bash
docker compose -f docker-compose.dev.yml up -d
docker compose -f docker-compose.dev.yml logs -f --tail=100 api
docker compose -f docker-compose.dev.yml ps
docker compose -f docker-compose.dev.yml down
docker compose -f docker-compose.dev.yml run --rm migrate
docker compose -f docker-compose.dev.yml exec api rc seed --demo
docker compose -f docker-compose.dev.yml down -v --remove-orphans
```

Runs execute real tools by default. Add a provider API key in Settings. The worker starts tool containers through the Docker socket and pulls the Kali image (`ghcr.io/martian56/redcell-kali:latest`) the first time a run needs it. To replay canned output instead, set `REDCELL_RUN_MODE=sim` in `.env` and restart with `docker compose -f docker-compose.dev.yml restart api worker`.

### Running the apps on the host

If you prefer to run the Python and web processes yourself (you need [uv](https://docs.astral.sh/uv/) and [bun](https://bun.sh/)), `./scripts/dev.sh` starts only the infrastructure in Docker, then installs deps, migrates, seeds and runs all three processes:

```bash
./scripts/dev.sh
```

Or by hand:

```bash
docker compose -f docker-compose.dev.yml up -d redis postgres seaweedfs
cp .env.example .env
sed 's/^VITE_API_MODE=.*/VITE_API_MODE=http/' apps/web/.env.example > apps/web/.env
uv sync --group live
uv run rc db upgrade
uv run rc seed
cd apps/api    && uv run uvicorn app.main:app --host 127.0.0.1 --port 8080
cd apps/worker && uv run arq worker.settings.WorkerSettings
cd apps/web    && bun install && bun run dev
```

`VITE_API_MODE=http` in `apps/web/.env` makes the web app talk to the API. Without it the web app shows demo data and accepts any login. `dev.sh` writes that file when it is missing and leaves an existing one alone. Do not run these next to the full dev stack: both use ports 8080 and 5183.

### Practice targets

Intentionally vulnerable apps to aim REDCELL at, all local:

```bash
docker compose -f docker-compose.targets.yml up -d
# DVWA http://localhost:8081 · Juice Shop http://localhost:3000 · WebGoat http://localhost:8082
```

They run as a separate compose project (`redcell-targets`), so starting, stopping or resetting them never touches the dev stack, and `make reset` never touches them. The Kali tool container uses the Docker host network, so a session can target them at the same `localhost` URLs. Stop them with `docker compose -f docker-compose.targets.yml down`.

## Deploy (self-host)

Run REDCELL on a server with the published images behind a Caddy reverse proxy, so the web app and API share one origin (no CORS) and HTTPS is handled for you. On a fresh Linux server with at least 20 GB of free disk and 2 GB of RAM (40 GB and 4 GB recommended), one command does it:

```bash
curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh | bash
```

It downloads REDCELL into `~/redcell`, installs git and Docker if they are missing, then asks how REDCELL will be reached:

1. **This server directly, no domain** - plain HTTP on the server IP. Good for a quick trial or a private network.
2. **A domain pointed straight at this server** - Caddy provisions a Let's Encrypt certificate automatically (point an A or AAAA record at the server first) and serves `https://your-domain`.
3. **A domain behind Cloudflare, Coolify, or another proxy or CDN** - the proxy provides the public HTTPS certificate and forwards to this server. The origin serves both plain HTTP (:80) and a self-signed HTTPS (:443), so it works with a proxy that connects over HTTP or one that accepts the origin's certificate (for Cloudflare, SSL mode Full; Full (strict) needs a Cloudflare Origin Certificate).

It writes your answers to `.env`, pulls the images, starts the stack, and prints the address and the generated admin password. Sign in as `admin` and change it. If you set `REDCELL_ADMIN_USERNAME` or `REDCELL_ADMIN_PASSWORD` before the first deploy, sign in with those instead; the script does not print a password you chose. To change how it is reached later, run `./deploy.sh` in `~/redcell` and pick a different option. Running the one-liner again updates the copy and redeploys.

To skip the questions, for example from a provisioning script, give the answers up front:

```bash
curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh \
  | REDCELL_DEPLOY_MODE=domain REDCELL_DOMAIN=redcell.example.com REDCELL_INSTALL_DOCKER=1 bash
```

`REDCELL_DEPLOY_MODE` is `ip`, `domain` or `proxy`. The `ip` mode also needs `REDCELL_ACCEPT_HTTP=1`, because it serves plain HTTP. `REDCELL_DIR` changes where the copy lives. If you would rather read the script first, clone the repository and run `./deploy.sh` yourself; it is the same thing.

Only ports 80 and 443 are published; Postgres, Redis, SeaweedFS, the API, and the web app stay on the internal network. Stored files are streamed through the API, so object storage is never exposed. See [docs/DEPLOY.md](docs/DEPLOY.md) for the details of each mode.

## Configuration

Backend config is one root `.env` (see `.env.example`), used by both the API and the worker. On a server, `docker-compose.yml` passes on the settings it lists; see [Settings in .env](docs/DEPLOY.md#settings-in-env). The ones worth knowing:

- `REDCELL_RUN_MODE`: `live` (default) or `sim`.
- `REDCELL_DATABASE_URL`, `REDCELL_REDIS_URL`, `REDCELL_S3_*`: infrastructure.
- `REDCELL_DATABASE_PASSWORD_FILE`: file with the database password, used when the URL has none or the default. The self-host stack generates it.
- `REDCELL_REDIS_PASSWORD_FILE`: file with the Redis password, used when the URL has none. The self-host stack generates it.
- `REDCELL_REDIS_CONNECT_ATTEMPTS`: Redis connection attempts at startup in live mode (default 5).
- `REDCELL_REDIS_CONNECT_DELAY`: seconds between two Redis connection attempts (default 1.0).
- `REDCELL_SECRET_KEY`: Fernet key for encrypting stored credentials. Set a real one before you go to production.
- `REDCELL_UPLOAD_MAX_MB`: size limit for a file added to a session, such as an app binary or source archive (100 MB). The API holds the file in memory while it stores it, so raise this only if the server has room.
- `REDCELL_ATTACHMENT_IMAGE_MAX_MB`, `REDCELL_ATTACHMENT_FILE_MAX_MB`, `REDCELL_ATTACHMENT_AUDIO_MAX_MB`, `REDCELL_ATTACHMENT_VIDEO_MAX_MB`: size limits for chat attachments (10, 25, 25 and 25 MB).
- `REDCELL_DEFAULT_PLUGINS`: plugins installed from GitHub on the first start (default `martian56/redcell-skills`). Leave it empty to install none.
- `REDCELL_GITHUB_TOKEN`: optional GitHub token for higher rate limits when plugins are looked up. It needs no permissions.

Provider API keys, the execution image, scope guardrails, and report branding live in the Settings page and are stored in the database, encrypted where they need to be.

## Project layout

```
apps/
  api/                 FastAPI: routers, WebSocket streams, auth
  worker/              arq worker: runs engagements and report generation
  web/                 React operator console
packages/
  core/redcell_core/   engine, models, repositories, storage, bus, reporting
  api-client/          the single typed client the UI talks to (mock + HTTP)
docker/                Kali execution image, web/api images, Caddy config
docker-compose.yml           full stack behind a Caddy reverse proxy (self-host)
docker-compose.dev.yml       contributor stack (infra, api, worker, web)
docker-compose.targets.yml   local vulnerable targets
install.sh                   one-line installer for a server (fetches the repo, runs deploy.sh)
deploy.sh                    self-host deploy, interactive or answered through the environment
```

## Documentation

- [How it compares](docs/COMPARISON.md) - what REDCELL does differently from a single-agent loop, advisory assistants, and scripted scanners, and where it is weaker.
- [Knowledge base](docs/KNOWLEDGE.md) - what runs learn and how it is used, and loading MITRE ATT&CK, OWASP WSTG, ASVS or your own JSONL.
- [Skills](docs/SKILLS.md) - composable per-technique playbooks the agent can select by objective, and how to add your own.
- [Chat attachments and helper models](docs/CHAT-MEDIA.md) - images, files and voice in the chat, which model reads them, and how they are served safely.
- [Architecture](docs/ARCHITECTURE.md) - the components, how a run flows, cross-process coordination.
- [Hardening & threat model](docs/HARDENING.md) - deploy safely, secrets, scope, and data retention. Read this before running REDCELL anywhere but your own machine.
- [Pre-authentication surface](docs/PRE-AUTH-SURFACE.md) - what an unauthenticated client can observe, and how to keep that minimal.
- [Context and compaction](docs/CONTEXT.md) - how full each agent's context is, what is kept when it is compacted, and watching one agent.
- [Cost & token accounting](docs/COST.md) - how run spend is measured, the price table, and OpenRouter real cost.
- [Command palette & shortcuts](docs/SHORTCUTS.md) - Cmd/Ctrl+K to search sessions, servers, and proxies, and keyboard navigation.
- [Updating](docs/UPDATING.md) - the in-app Update button and updating from the shell.
- [Console shell](docs/APP-SHELL.md) - the sidebar, menus, and dropdown positioning rules.
- [Form controls](docs/FORMS.md) - the searchable combobox and when to use it over a native select.

## Contributors

<a href="https://github.com/martian56/redcell/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=martian56/redcell" alt="Contributors" />
</a>

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests, and conventions, and the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues privately through [SECURITY.md](SECURITY.md), not public issues.

New here? Issues labelled [good first issue](https://github.com/martian56/redcell/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) are small and self-contained, and [help wanted](https://github.com/martian56/redcell/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) marks the ones we would like a hand with. Comment on an issue before you start so two people do not do the same work.

## Legal notice and responsible use

REDCELL is intended solely for education, research, and legal, authorized security testing. Acceptable use includes your own systems and labs, deliberately vulnerable practice targets, capture-the-flag events, and engagements you are contracted to perform with the target owner's explicit written permission and a defined scope.

Do not use REDCELL to test any system, network, account, or data that you do not own or are not clearly authorized in writing to test. Testing without authorization, reaching systems or data you have no right to, or disrupting services you do not control is illegal.

- In Azerbaijan, unauthorized access to computer systems and the unlawful seizure of or interference with computer information are criminal offences under the Criminal Code of the Republic of Azerbaijan (articles 271, 272, and 273). Azerbaijan is also a party to the Council of Europe Convention on Cybercrime (the Budapest Convention), in force for the country since 2010.
- Comparable laws apply worldwide, including the Budapest Convention and its parties, EU Directive 2013/40/EU on attacks against information systems, the United Kingdom Computer Misuse Act 1990, and the United States Computer Fraud and Abuse Act (18 U.S.C. § 1030). Wherever you are, and wherever the target is, unauthorized testing is very likely a crime.

You are solely responsible for obtaining proper authorization, staying within scope, and complying with all applicable local, national, and international laws, along with any contracts, rules of engagement, and provider terms of service. Get written permission before you test, and keep a copy.

REDCELL is provided "as is", without warranty of any kind. The authors and contributors accept no liability for any damage, loss, or legal consequence arising from its use or misuse. This notice is general information, not legal advice; if you are unsure whether an activity is lawful, consult a qualified lawyer in the relevant jurisdiction.
