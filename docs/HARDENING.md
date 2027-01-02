# Hardening & threat model

REDCELL runs real offensive tooling, catches reverse shells, and stores provider
API keys and SSH credentials. Treat it as sensitive infrastructure.

> **Never expose REDCELL to the public internet.** Bind it to localhost or a
> private network, put it behind a VPN or an authenticated reverse proxy with
> TLS, and restrict who can reach it. The console has a single operator account;
> it is not a multi-tenant, internet-facing service.

For exactly what an unauthenticated client can observe and how to keep it minimal, see [PRE-AUTH-SURFACE.md](PRE-AUTH-SURFACE.md).

## Threat model in one paragraph

The console is the control plane for tools that can compromise machines. The main
risks are: someone other than the operator reaching the console (or its API/WebSocket
endpoints), a deployment running on the shipped/default secrets, the agent acting
outside the authorized scope, and stored loot/credentials leaking. The items below
address each.

## Deploying safely

- **Set `REDCELL_ENV` to something other than `dev`.** Outside dev the app refuses
  to start on the built-in placeholder secrets and fails fast until real ones are
  provided.
- **Provide real secrets.** `REDCELL_JWT_SECRET`, `REDCELL_SECRET_KEY` (a Fernet
  key), `REDCELL_ADMIN_PASSWORD`, a database password (in `REDCELL_DATABASE_URL`,
  or in the file `REDCELL_DATABASE_PASSWORD_FILE` points at) and a Redis password (in
  `REDCELL_REDIS_URL` or `REDCELL_REDIS_PASSWORD_FILE`) - via env vars or `*_FILE`
  paths. The shipped `docker compose up` generates unique ones into a volume
  on first run and prints the admin password once; change it after logging in. Never
  reuse the dev values. See [Database password](DEPLOY.md#database-password).
- **Serve over HTTPS and keep secure cookies on.** The default compose sets
  `REDCELL_COOKIE_SECURE=true`; the `docker-compose.local.yml` override turns it off
  only for local http. Behind a TLS reverse proxy, keep it on.
- **Lock down the network.** The API binds `127.0.0.1` by default. Do not publish
  it, the worker, Postgres, Redis, or SeaweedFS to untrusted networks. The Kali
  container runs with host networking so it can reach targets and catch shells;
  run REDCELL on a host you control and segment it from anything you care about.
- **Point code sessions at a project folder.** A code session can mount a local folder
  read-only into its tool container. REDCELL refuses `/`, system folders (such as
  `/etc`, `/proc`, `/sys`, `/dev`, `/run`, `/var/run` and `/var/lib/docker`), home
  folders themselves and hidden folders directly inside them, and folders that hold a
  Docker socket. The path is checked when the session is saved and again when the run
  starts. In the default install the API and the worker run in containers, so they
  can't see where a symlink on the host leads: do not use a link to a system folder.
- **Scope every engagement.** Set the session scope; the engine enforces it in code
  at the tool boundary (out-of-scope targets are refused, and an obviously
  destructive `run_command` is blocked). Scope is matched by host, never by port: an
  entry such as `example.com:8080` puts the whole host `example.com` in scope, on
  every port. An empty scope is unrestricted by design: only leave it empty on a lab
  you own.
- **Exclude hosts that must not be touched.** List them in the session's Exclusions
  field, one per line: a host (`admin.example.com`, which also covers its subdomains),
  a wildcard (`*.example.com`, which also covers `example.com`), an IP address, a CIDR
  range or a URL. Like scope, a URL is matched by its host only. An exclusion wins over
  the scope, and it also applies when the scope is empty. A range that overlaps an
  excluded address is refused as a whole. The list is read again before each check, so
  a change also counts for a run that is already going. It does not stop a command that
  has already passed its check: stop the run if that command must not continue. Stopping
  the run does not end a command already sent to a reverse shell, so end that one on the
  target.
- **Rotate provider keys** you add in Settings if the host is ever compromised;
  they are encrypted at rest with `REDCELL_SECRET_KEY`, so that key is as sensitive
  as the keys themselves.

## Engagement modes

Every run has an engagement mode that sets how far the agent may go. REDCELL picks
it when the run starts, from the run's instruction and the session's rules of
engagement, and posts it to the run's activity feed with the phrase that set it
(for example `engagement mode: read_only (triggered by "Read-only" in the run
instruction)`).

| Mode | What the agent may do |
| --- | --- |
| `full` | The default. No limits beyond scope, the destructive-command denylist and interception. |
| `no_exploit` | Find and confirm weaknesses, with at most one harmless proof each (one benign command such as `id`, sqlmap detection). No exploitation past that proof. |
| `read_only` | Observe and probe only. Nothing that changes state on the target. |

**Trigger phrases.** Matching ignores case. A phrase only counts when it reads as a
rule, so "a read-only filesystem was found" or "no exploit was found" does not
change the mode. If several phrases match, the strictest mode wins.

- `read_only`: "Read-only" at the start of a sentence or line (as in "Read-only:" or
  "Read-only."), "read-only engagement / assessment / test / testing / run", "keep it /
  stay / operate read-only", "do not (or don't, never, must not) change / modify / alter /
  write / delete data (or state, anything, records)", "no changes to the target / data /
  systems", "no state-changing requests", "passive only", "passive recon only", "only
  passive", "recon only", "reconnaissance-only", "non-destructive only", "observe only".
- `no_exploit`: "do not (or don't, never, must not) exploit", "do not attempt to exploit",
  "no exploitation", "without exploiting", "exploitation is out of scope / not allowed",
  "no post-exploitation", "do not do any post-exploitation", "detection only", "find and
  confirm only".

The patterns live in `packages/core/redcell_core/engine/engagement.py`.

**What a restricted mode does.**

- A hard constraints block, with the mode and the verbatim run instruction and rules of
  engagement, goes into the orchestrator's system context and into every executor's
  context, and is stated again whenever an executor report mentions new access (a shell,
  credentials, code execution). It overrides the general "chain toward impact" guidance and
  the playbooks. Executors are no longer told to spray recovered credentials.
- The tool gate refuses, in both restricted modes: `start_listener`, `open_pivot` and
  `shell_exec` (orchestrator and executors); Metasploit `exploit/`, `post/`, `payload/` and
  `auxiliary/admin/` modules; and any `run_command` that is a reverse shell one-liner or
  listener (`/dev/tcp`, `nc -e`, `nc -l`, socat exec, mkfifo, scripted sockets), msfvenom or
  an exploit module, an `exploit*.py`-style script, sqlmap past detection (`--os-*`,
  `--file-*`, `--sql-shell`, `--sql-query`, `--dump`, `--dump-all`, `--passwords`, `-a`),
  SQL writes through a client or injection (`INTO OUTFILE`, `INSERT`, `UPDATE`, `DELETE`,
  `DROP`, `xp_cmdshell`), web shell content, uploads of executable files, hash cracking
  (john, hashcat), logging in with recovered credentials (sshpass), persistence
  (authorized_keys, crontab, new accounts, system files), lateral movement and credential
  dumping (impacket, evil-winrm, mimikatz, netexec exec flags) and pivoting (chisel,
  ligolo, sshuttle, SSH forwarding).
- `read_only` also refuses brute forcing (hydra, medusa, patator, ncrack, crowbar,
  kerbrute, wpscan passwords, netexec spraying), sqlmap at `--risk 3`, any curl upload or
  `PUT`, `PATCH` or `DELETE` request, wget write methods, and SMB share writes.
- Ordinary recon still runs: curl GET and POST, nmap, nuclei, ffuf, gobuster, sqlmap
  detection, browser actions, searchsploit and the like.
- A refused action returns a tool result starting with "blocked by the operator's
  engagement mode", is posted to the activity feed, is counted, and its decision log entry
  gets the outcome `blocked`.
- If a reverse shell connects anyway (a listener left from an earlier run, or a target
  calling back), REDCELL closes it at once and records it as a closed shell instead of
  handing it to the agent.

**Lifting a mode.** When the orchestrator believes a blocked step is needed it calls
`request_mode_change`, which asks you in the run chat with the options "Allow" and "Keep
the current mode". Only a plain yes ("Allow", "yes", "go ahead") raises the mode, and only
for the rest of that run; anything hedged ("yes but not the database") or negative keeps
it. To start a run without limits, leave the limiting phrase out of its instruction and of
the rules of engagement. The raised mode is not saved, so a run resumed after a worker
restart starts again from the detected mode.

**Signed answers.** Your answers, messages and interception decisions reach the engine
through Redis. The API signs each one with a key derived from `REDCELL_SECRET_KEY`, and the
engine ignores one without a valid signature for that run, so write access to Redis alone is
not enough to lift a mode. The API and the worker need the same `REDCELL_SECRET_KEY`, and
their clocks must agree to within 30 seconds.

**Truthful status.** The orchestrator has a `run_facts` tool that returns REDCELL's own
record: the mode, reverse shells caught, listeners open, executors running, findings by
severity and blocked actions. It is told to check it before telling you whether
something did or did not happen. The summary it passes to `finish` is always posted to
the run chat as the closing message.

## Interception modes

Each session has an interception mode. It is read again for every tool call
that goes through interception, so changing it on a live session takes effect
on the next such call.

| Mode | What happens |
| --- | --- |
| `autonomous` | Tool calls run without asking. Interception rules are not checked. |
| `supervised` | A call is blocked when the first rule that matches it is a `deny` rule. Every other call pauses for your approval, even if an `allow` rule matches it. Bookkeeping tools such as `update_plan`, `record_finding`, `report` and `finish` are the exception: they only pause when a `pause` rule matches them. |
| `rules` | Only your rules act. A call that matches no rule, or matches an `allow` rule, runs without asking. |

**Rules.** Rules belong to a session and are written in the Interception
panel, on the Rules tab. They are checked from newest to oldest and the first
one that matches a call decides it, so a newer rule wins when two overlap. A
rule has four fields:

- **Tool**: an exact tool name, or blank to match every tool.
- **Pattern**: the text to look for in the call arguments.
- **Type**: how the pattern is matched. `literal` looks for the pattern as a
  substring of the JSON-encoded arguments. `prefix` matches when any string
  argument value starts with the pattern, ignoring leading spaces. `regex`
  searches the JSON-encoded arguments with a regular expression, which is
  checked when the rule is created.
- **Action**: `pause` asks you before the call runs, `deny` blocks it, and
  `allow` lets it run without asking in `rules` mode. In `supervised` mode an
  `allow` rule does not skip the approval.

**Approvals.** A paused call appears as a "Waiting for approval" card in the
run chat and on the Pending tab of the Interception panel, with its tool and
arguments. It also shows the ID of the `pause` rule that matched, or
`supervised` when the mode itself asked. The run feed shows that it is
awaiting operator approval, and you get an "A run is waiting for approval"
notification that links to the session. In the chat or the panel you can
Approve the call, Deny it, or choose "Approve all of this kind for this run".
That also approves every other pending call of the same tool in the run, and
later calls of that tool run without asking until the run ends, even if a
`pause` rule matches them. They are still blocked when the first rule that
matches is a `deny` rule. Decided calls stay visible on the History tab. If
nobody answers within five minutes, the call is denied and does not run. The
History tab then shows `timeout` under "Decided by". The agent is told and
carries on without that call, so a supervised run that is left alone gets
little done.

**Coverage.** Interception applies to the tool calls of the orchestrator and of
every executor: commands, scans, browser actions, Metasploit, device actions and
commands on caught shells. The chat card and the run feed name the agent that is
asking. Up to three executors work at the same time, so more than one approval
can be waiting. Calls that the scope, the engagement mode or the
destructive-command denylist refuses are refused without asking you.

Interception looks at the call an agent makes, not at what the command does once
it runs, so read a script before you approve the command that starts it. Steps
REDCELL takes by itself, such as connecting the VPN or cleaning up tracked
changes at the end of a run, are not tool calls and do not ask.

## Data retention

- **Loot and credentials** the agent captures are stored in Postgres (the `loot`
  table) and SeaweedFS (the `loot` bucket), encrypted where marked sensitive. There is
  no automatic expiry today - treat the database and buckets as holding live secrets
  for the duration you keep them, and purge a session's data when the engagement
  ends if you do not need the record.
- **Reports** (PDF/JSON/SARIF) live in the `reports` bucket; delete them when no
  longer needed. Deleting a report also deletes its files. In 0.21.0 and earlier the
  files stayed behind: list them with `GET /sessions/{id}/files?kind=report` and remove
  the ones you do not need with `DELETE /files/{id}`.
- **Checkpoints** contain run conversation state and live in the same Postgres
  database (the checkpoints tables managed by LangGraph), not in a local worker
  file. They are included in every `pg_dump`, so treat database backups as
  holding recent agent conversation state.

## Authorized use only

Point REDCELL only at systems you own or are contracted to test, and stay within
the rules of engagement. See [SECURITY.md](../SECURITY.md) to report a vulnerability
in REDCELL itself.
