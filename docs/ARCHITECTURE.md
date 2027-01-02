# Architecture

REDCELL runs a team of LLM agents through a penetration test. The operator watches
and steers from a web console; the actual tools run inside a Kali container.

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

## The pieces

- **`apps/web`** - the React operator console. Talks to the API through one typed
  client (`packages/api-client`) that has a mock backend (demo, no server) and an
  HTTP backend. Live data (activity feed, terminals, the agent's browser) streams
  over WebSockets; the rest refreshes on a short poll.
- **`apps/api`** - FastAPI. REST routers, WebSocket fan-out, cookie/JWT auth. It
  does **not** run agents: it queues a run and relays worker output to the browser.
- **`apps/worker`** - an `arq` worker. Consumes jobs from Redis and executes them:
  - `run_engagement` - runs an engagement.
  - `plan_turn` - runs one turn of a session's planning conversation.
  - `resume_running` - checkpoint recovery on restart.
  - `operate_shell` - runs an interactive operator shell.
  - `generate_report` - generates a report.
  - `retest_finding` - retests a single finding (notifies if its status changes).
  - `retest_findings` - retests multiple findings for a session with one summary
    notification.
  - `reindex_embeddings` - embeds knowledge entries and run summaries (also a cron
    job every 10 minutes and at startup).
  - `compact_run` - compacts an idle run's context.
- **`packages/core/redcell_core`** - the shared library:
  - `engine/` - the agent loop (`runner.py`, a LangGraph plan/act loop over an
    orchestrator and executor agents), the structured tools (`nmap`, `webscan`,
    `msf`), execution backends (`execution.py`: local Docker / remote Docker over
    SSH / sim), the browser driver, pivoting, reporting, and the scope guardrail
    (`scope.py`).
  - `models/`, `repositories/` - async SQLAlchemy models and data access.
  - `bus.py` - Redis pub/sub (with an in-process fallback) for events, chat, shell
    I/O, and run control.
  - `storage.py` - S3/SeaweedFS for uploads, loot, and reports.
  - `config.py`, `security.py`, `logs.py`, `steer.py`.

## How a run flows

1. The operator opens a new session with a first chat message. The API creates a
   draft session in `planning` with a planning run, and enqueues `plan_turn`. The
   worker's `PlanningRunner` (engine/planning) answers as the orchestrator with a
   planning prompt and only the planning tools: light footprinting of hosts the
   operator named, `propose_settings` and `request_start`, all checked in
   `engine/planning/gate.py`. Proposals fill the draft (scope, targets, ROE, brief,
   server, proxy or VPN, model) and appear as settings cards in the chat.
   The run starts only from the operator: the start route (the card's Start run,
   `/start`, the Session settings panel) or an operator message that confirms a start
   card the planner showed. The API then marks the session active, creates the
   first run and enqueues `run_engagement`. The planning conversation is handed to
   that run as notes, and its messages and cost stay in the session history.
2. The worker's `LiveRunner` loads the run, starts the execution backend (a Kali
   container), stages any assessment files into it, and runs the orchestrator loop.
3. The orchestrator plans and delegates objectives to executor agents, which run
   tools (scoped and shell-quoted) inside the container and record findings, loot,
   and hosts. Every tool command is cancellable.
4. Output streams to Redis; the API relays it to the console over WebSockets. The
   operator can steer the live run through chat, or stop it. Attachments on an
   operator message go to the orchestrator's model natively when it accepts that
   content, or through a helper model (`engine/media.py`, resolved by
   `redcell_core/helper_models.py`); agents post screenshots and files back with
   `show_to_operator`. See [Chat attachments and helper models](CHAT-MEDIA.md).
5. Every step checkpoints to Postgres, so a crash or restart resumes via
   `resume_running`.

## Cross-process coordination

- **Events / chat / shell** - Redis pub/sub channels (`bus.py`), relayed to the
  browser by the API's WebSocket routes.
- **Run control** - the API publishes `pause`/`resume`/`stop`/`interrupt` on a
  control channel; the worker's control watcher cancels in-flight work.
- **Steer queue** - operator directives the orchestrator drains at each plan step.
- **Chat queue** - operator messages sent while the planner, or the chat of a
  finished run, is still answering wait in `queued_messages` and are delivered in
  order, each after the reply before it. What is still queued when planning ends
  goes to the first run as steer. Stopping a reply, or sending a queued message
  now, names the message being answered in Redis, and the process producing that
  reply cancels its model call. On a live run Stop is the `interrupt` control
  action: it cancels running commands and the run carries on.
- **Checkpoints** - a Postgres store (in the same database) so runs survive restarts.

## Engagement kinds

A session kind (`general`, `network`, `osint`, `code`, `mobile`) decides the system
prompts the orchestrator and its executors get, plus a few runtime switches. Each
kind is a `Kind` descriptor in `redcell_core/engine/kinds/`. A descriptor lists the
prompt sections to assemble, in order, for each audience. Sections shared by
several kinds live once in `kinds/sections.py` (for example `objective`,
`run_brief`, `tradecraft`, `operator_comms`, `task_plan`, `plain_text`); a kind only
defines the sections that are really its own. A section is a fixed string or a
function of the context, so mode-dependent text (engagement modes) is decided
inside the section, not in each kind.

### Adding a kind

Write one descriptor and add it to `KINDS` in `kinds/registry.py`:

```python
from .descriptor import Kind
from .sections import executor, orchestrator

FIRMWARE = Kind(
    id="firmware",
    label="Firmware",
    orchestrator_sections=(
        "firmware_role", "objective", "run_brief", "assessment_files", "header_end",
        "operator_comms", "task_plan", "finish_review", "plain_text",
    ),
    executor_sections=("firmware_role", "manual_testing", "report"),
    sections=(
        orchestrator("firmware_role", "You lead an authorized firmware review. ...\n\n"),
        executor("firmware_role", lambda ctx: f"You are the '{ctx.name}' executor. Objective: {ctx.objective}\n"),
    ),
    default_skills=("Secrets and credentials in source code",),
    exploits=False,
)
```

Each section supplies its own trailing newlines, so the prompt is the sections
joined in order. Names resolve against the kind's own sections first, then the
shared ones; an unknown name, or a kind section that reuses a shared name, fails
when the descriptor is built. `default_skills` names playbooks (or keywords) that
get a small ranking boost for this kind; see [Skills](SKILLS.md). Also add the id
to `SESSION_KINDS` in `redcell_core/skills/overlay.py` and to any playbook
frontmatter `kinds` that should apply to it. The golden prompts in
`packages/core/tests/golden/kinds/` pin every kind and engagement mode; regenerate
them with `python packages/core/tests/test_kind_prompts_golden.py` when you change
prompt text on purpose, and review the diff.
