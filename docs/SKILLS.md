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
contains the session kind. Whole-word and phrase matches count; a match in the
skill name counts more. The top few skills with a score above zero are returned,
ties broken by name. Selection is deterministic: no embeddings and no model calls.

## Adding your own

Set `REDCELL_SKILLS_DIR` to a directory of skills. Each skill is either a
`*.md` file or a `*/SKILL.md` file in a subdirectory. A user skill with the same
`name` as a built-in replaces it.

## How playbooks reach a run

Playbooks are injected into executors, not the orchestrator. When the orchestrator
calls `delegate`, the engine picks playbooks for that executor and renders them into
its system context before the executor's loop starts:

- Automatic selection: `select_skills(objective, session_kind)` picks up to two
  playbooks that match the delegated objective. If nothing matches, no playbook
  context is added.
- Forced selection: `delegate` accepts an optional `skills` list of playbook names.
  Named playbooks are loaded first (then the automatic matches, de-duplicated).
  Unknown names are ignored and reported back in the `delegate` tool result under
  `unknown_skills`.

When playbooks load, the engine emits an executor event naming them, so they appear
in the activity feed. The orchestrator discovers what is available with the
`list_skills` tool, which returns the skill index (name, description, kinds) filtered
to the session kind.
