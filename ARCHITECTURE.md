# Architecture

High-level overview of REDCELL's components and how they fit together.

## System diagram

```
                        +-------------------+
                        |   Web UI (React)  |
                        |   apps/web        |
                        +--------+----------+
                                 |
                            HTTP | WebSocket
                                 |
                        +--------v----------+
                        |   API (FastAPI)   |
                        |   apps/api        |
                        +---+----------+----+
                            |          |
                   +--------v--+  +----v--------+
                   | PostgreSQL |  |    Redis    |
                   |  (state)   |  | (pub/sub,  |
                   +--------+--+  |  queue)     |
                            |     +----+--------+
                            |          |
                        +---v----------v----+
                        |  Worker (arq)     |
                        |  apps/worker      |
                        +--------+----------+
                                 |
                        +--------v----------+
                        |   Core Engine     |
                        | packages/core     |
                        +--------+----------+
                                 |
                   +-------------+-------------+
                   |             |             |
              +----v----+  +----v----+  +-----v-----+
              | LiteLLM |  |  Exec   |  | SeaweedFS |
              | (LLM)   |  | (Kali   |  | (object   |
              |         |  | Docker) |  |  storage) |
              +---------+  +---------+  +-----------+
```

## Components

### Web UI (`apps/web`)

React + Vite + TypeScript single-page application. Tailwind CSS for styling.
Communicates with the API over HTTP for CRUD and WebSocket for live streaming
(events, chat, shell I/O, notifications). The API client library lives in
`packages/api-client` and is shared between the web app and any future clients.

### API (`apps/api`)

FastAPI application serving REST endpoints and WebSocket streams. Handles
authentication (session cookies), request validation, and delegates work to the
core library or the worker queue. Stateless: all persistent state is in
PostgreSQL, all ephemeral state in Redis.

### Worker (`apps/worker`)

An [arq](https://arq-docs.helpmanual.io/) worker process that runs long-lived
background tasks: engagement runs, shell sessions, report generation, and
finding retests. Tasks are enqueued via Redis and executed asynchronously.
Multiple workers can run concurrently.

### Core (`packages/core`)

The shared Python library containing:

- **Models** (`models/`): SQLAlchemy ORM definitions for all database tables.
- **Repositories** (`repositories/`): async data-access functions, one module
  per aggregate (sessions, findings, runs, etc.).
- **Schemas** (`schemas.py`): Pydantic models for API I/O, serialized as
  camelCase to match the TypeScript client contract.
- **Engine** (`engine/`): the AI orchestration layer.
  - `runner.py`: the LiveRunner that drives a full engagement using LangGraph.
  - `simulator.py`: a deterministic simulator for development and demos.
  - `llm.py`: provider-agnostic LLM client built on LiteLLM.
  - `execution.py`: manages Kali Docker containers for tool execution.
  - `scope.py`: enforces engagement scope (in-scope target validation and destructive-command denylist).
  - `governor.py`: `NoiseGovernor` spaces out scans, page loads and commands aimed at the same host, with `quiet`,
    `balanced`, and `aggressive` profiles. It does not limit the requests a tool sends once it runs.
  - `reporting/`: PDF, JSON, and SARIF report generation.
- **Bus** (`bus.py`): Redis pub/sub abstraction for real-time events, with an
  in-process fallback for single-node development.
- **Queue** (`queue.py`): arq job queue helpers shared by the API and worker.

### API Client (`packages/api-client`)

TypeScript library defining the `ApiClient` interface and types. The HTTP
implementation (`http/httpClient.ts`) talks to the FastAPI backend. A mock
client exists for offline development.

## Data flow

### Session and run lifecycle

1. The operator creates a **session** (a project scoping an engagement) via the
   UI. Sessions define scope (target hosts/URLs), rules of engagement, and the
   LLM provider/model to use.

2. The operator starts a **run** within the session. The API creates the run
   record, seeds a root agent, and enqueues a `run_engagement` job.

3. The worker picks up the job. In live mode, the `LiveRunner` initializes a
   LangGraph state machine that orchestrates multiple AI agents. In sim mode,
   the `Simulator` replays canned data.

4. During execution, agents make LLM calls (via LiteLLM) to plan and execute
   attacks. Tool calls are executed in a Kali Docker container. Findings, hosts,
   loot, and events are recorded to the database and streamed over WebSocket.

5. The operator can interact in real time: chat with the AI, steer agents,
   take/release browser control, and open interactive shells.

6. After a run completes, the operator can generate reports, retest findings,
   and triage results.

## LLM integration

REDCELL uses [LiteLLM](https://docs.litellm.ai/) as a universal LLM gateway.
This supports 50+ providers (OpenAI, Anthropic, Google, Mistral, local Ollama,
etc.) through a single interface. Provider API keys are stored encrypted in the
database, not in environment variables. The `LlmClient` class in
`engine/llm.py` handles model routing, cost tracking, and retry logic.

## Real-time communication

- **WebSocket channels**: the API exposes per-resource WebSocket endpoints for
  events, chat, shell I/O, browser control, and notifications.
- **Redis pub/sub**: the bus (`bus.py`) bridges the worker and API processes.
  When the worker records a finding or streams a tool output, it publishes to
  Redis; the API's WebSocket handlers subscribe and forward to connected
  clients.
- **Fallback**: when Redis is unreachable, the bus uses an in-process pub/sub.
  This works for single-process development but does not span API/worker.

## Storage

- **PostgreSQL**: all persistent state (sessions, runs, findings, agents, users,
  settings, credentials, notifications).
- **Redis**: job queue (arq), pub/sub for live events, ephemeral steer state.
- **SeaweedFS**: object storage for uploaded files, generated reports, and other
  binary artifacts. Runs on port 8333 with a healthcheck at `/healthz`.

## Security model

- **Scope enforcement**: every tool execution is validated against the session's
  defined scope. The scope module checks target hosts and URLs. It also holds
  the destructive-command denylist, which is checked for `run_command` and
  `shell_exec`. Pacing is separate, in `governor.py`.
- **Credential encryption**: provider API keys and server credentials are
  encrypted at rest in the database using Fernet symmetric encryption.
- **Authentication**: cookie-based session auth with bcrypt password hashing.
- **Container isolation**: offensive tools run inside ephemeral Kali Docker
  containers, isolated from the host.
- **Rules of engagement**: each session can define constraints that the AI
  agents must follow during execution.
