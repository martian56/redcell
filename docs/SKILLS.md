# Skills

A skill is a short, composable playbook for one technique, written as a Markdown
file with frontmatter. Skills let the agent load task-specific guidance by
objective instead of relying only on a few hardcoded system prompts.

The built-in skills ship inside `redcell_core.skills.builtin`. You can add your
own without touching the package.

## Frontmatter fields

Each skill starts with a `---` delimited block of `key: value` lines. List values
are comma separated or written as `[a, b]`.

- `name`: unique display name. A user skill with the same name replaces a built-in.
- `description`: one line summary.
- `kinds`: session kinds the skill applies to (`network`, `general`, `osint`, `code`, `mobile`). Empty means all kinds.
- `keywords`: lowercase trigger words or phrases used for selection.
- `tools`: optional tool names the playbook relies on.
- `public_targets_only`: optional, `true` or `false` (default `false`). Set it on
  playbooks that only make sense against public internet assets, such as passive
  OSINT. Automatic selection then skips the playbook when the target is a loopback
  or private-range address or an internal name (`localhost`, `.local`, `.internal`,
  `.localhost`, `.lan`, `.home.arpa`, `.localdomain`, or a single-label host).

The body after the frontmatter is the guidance text.

Example:

```
---
name: SQL injection testing
description: Test request parameters and forms for SQL injection, conservatively and in scope.
kinds: [network, general]
keywords: [sql injection, sqli, login form, query parameter]
tools: [sqlmap, record_finding]
---

Use this when an endpoint takes input that may reach a database...
```

## How selection works

`select_skills(objective, kind)` scores each eligible skill by keyword matches in
the lowercased objective. A skill is eligible when its `kinds` is empty or
contains the session kind; the kind alone never adds to the score. Whole-word and
phrase matches count 1 each; a keyword that also appears in the skill name counts 2.

- The best skill needs a score of at least 2: two keyword matches, or one match on
  a keyword that names the skill. A single generic word is not enough.
- Each further skill also needs at least 2, and at least half the best score, so a
  weak runner-up is not attached next to a strong match.
- Skills with `public_targets_only: true` are skipped when every host named in the
  objective is non-public. If the objective names no host, the session targets are
  checked instead.
- A kind can name default playbooks (`default_skills` on its descriptor, by name
  or keyword). During automatic selection for that kind, a default playbook that
  already qualifies gets half a point for ranking, so it wins ties and close calls.
  The boost never makes a playbook qualify, and the half-of-best cutoff still uses
  the unboosted scores. Network boosts web reconnaissance, OSINT the passive
  subdomain playbook, and code review the secrets playbook.

Returning one skill or none is normal. Ties break by name. Selection is
deterministic: no embeddings and no model calls.

## Adding your own

Set `REDCELL_SKILLS_DIR` to a directory of skills. Each skill is either a
`*.md` file or a `*/SKILL.md` file in a subdirectory. A user skill with the same
`name` as a built-in replaces it.

## Managing playbooks

Operators can manage playbooks from the API (and the console) without touching the
filesystem. The API lives under `/api/v1/skills` and needs a signed-in user:

- `GET /skills` lists every playbook with its `source` (`builtin`, `directory` or
  `custom`), whether it is `enabled`, whether it `overridesBuiltin`, and whether it is
  `customized` (has a stored change that `DELETE` would undo).
- `GET /skills/{name}` returns one playbook, including its full Markdown.
- `PUT /skills/{name}` saves a custom playbook from a `body` holding the full Markdown,
  frontmatter included. A custom playbook with the name of a built-in or directory
  playbook replaces it. The body must parse, its `name` must match the one in the path
  (or be left out), `kinds` must be real session kinds, and it is capped at 64 KB. Names
  are 1 to 80 characters of letters, digits, spaces and `. _ - + ( )`.
- `PATCH /skills/{name}` with `{"enabled": false}` turns any playbook off, built-ins
  included. A disabled playbook is never picked automatically, is left out of
  `list_skills`, and a `delegate` call that names it reports it under `unknown_skills`.
- `DELETE /skills/{name}` removes the stored change: a custom playbook disappears, and
  an overridden or disabled built-in goes back to how it ships.

Names match case-insensitively. Stored playbooks are kept in the `skills` table and are
read when a run starts, so a change applies to the next run, not to one already going.
Playbook text is only ever placed into the executor prompt; it is never run or templated.

## How playbooks reach a run

Playbooks are injected into executors, not the orchestrator. When the orchestrator
calls `delegate`, the engine picks playbooks for that executor and renders them into
its system context before the executor's loop starts:

- Automatic selection: `select_skills(objective, session_kind)` picks up to two
  playbooks that match the delegated objective well enough (see above). If nothing
  matches, no playbook context is added.
- Forced selection: `delegate` accepts an optional `skills` list of playbook names.
  Named playbooks are loaded first (then the automatic matches, de-duplicated).
  Forced playbooks skip the score thresholds and the `public_targets_only` filter.
  Unknown names are ignored and reported back in the `delegate` tool result under
  `unknown_skills`.

When playbooks load, the engine emits an executor event naming them, so they appear
in the activity feed. The orchestrator discovers what is available with the
`list_skills` tool, which returns the skill index (name, description, kinds) filtered
to the session kind.

## Attaching playbooks from the chat

Typing `/` at the start of a line in the run chat opens a menu of the playbooks that
are enabled for the session kind (each named by its slug, such as
`/sql-injection-testing`) and a few run commands (`/new-run`, `/priority`,
`/playbooks`, `/report`, and `/pause`, `/resume` or `/stop` when they apply). Picking a
playbook attaches it to the message as a chip; more than one can be attached.

`POST /runs/{id}/chat` takes the names in an optional `playbooks` list (names or slugs,
case-insensitive, at most 8). Each must be an enabled playbook that applies to the
session kind, or the request fails with a 422 that names it. The canonical names are
stored on the chat message and pass with the steer to the engine, which tells the
orchestrator about them and forces them into every executor launched by its next
`delegate` turn, through the same path as the `skills` argument of `delegate`. They
are kept in the run's graph state, so a worker restart does not lose them, and are dropped
once a delegation has carried them. When the steer queue cannot keep the message, the
send fails with a 503 and nothing is stored, so the operator can send it again. A message with playbooks sent to a
finished run reopens the run directly instead of asking the model whether to continue.
If an attached playbook was enabled after the run started, the run reloads its
playbooks from the database when the message arrives.
