# How REDCELL compares

This is a feature-level comparison, not a benchmark. It describes what REDCELL
does differently from the common alternatives, grounded in capabilities that are
actually shipped in this repository. Where REDCELL is weaker, that is stated too.
Numbers (findings, coverage, cost) depend on the target and the model you point
it at, so this page does not quote any.

## The alternatives

- **A single-agent LLM loop** — one model in a tool-calling loop (the pattern most
  "AI hacker" demos use).
- **Advisory assistants** (PentestGPT and similar) — the model suggests commands
  and you run them by hand.
- **Scripted scanners** (nmap NSE, nuclei, a SOAR playbook) — deterministic, no
  model in the loop.
- **A human pentester** — the real baseline.

## Where REDCELL is different

| Capability | REDCELL | Single-agent loop | Advisory assistant | Scripted scanner |
| --- | --- | --- | --- | --- |
| Runs real tools itself | Yes, in an isolated Kali container | Sometimes | No (you run them) | Yes |
| Plans across multiple agents | Orchestrator delegates to executors | No | No | No |
| Operator can steer mid-run | Yes, chat drives the orchestrator | Rare | You are the loop | No |
| Asks before destructive actions | `ask_operator` + scope guardrail | Usually not | N/A | No |
| Scope enforcement | Destructive-command block + LLM scope judge | No | No | Config only |
| Untrusted output is fenced off | Yes, nonce-framed so a target cannot inject instructions | No | No | N/A |
| Spend is capped | Token budget halts the run | No | N/A | N/A |
| Reasoning is visible | Streamed to the activity feed | No | Partial | N/A |
| Findings are deduped and CWE-checked | Yes | No | No | Partial |
| Survives a crash | Checkpointed, resumes mid-run | No | No | N/A |
| Model choice | Provider-agnostic via LiteLLM (large live catalog) | Varies | Varies | None |
| Post-exploitation | Catches reverse shells, pivots, drives a browser, mobile | Rare | No | No |
| Writes the report | Yes | No | No | No |

## Why the differences matter

- **It does the work, not just the advice.** Executor agents run the tools and
  read the output, so an engagement moves without a human typing every command.
- **It is steerable and safe to leave running.** The operator can redirect it in
  chat; the scope guardrail and the operator-ask gate keep it inside the agreed
  boundary; the token budget stops runaway spend; and untrusted tool output is
  fenced so a hostile target cannot hijack the agent through a banner or a page.
- **It is auditable.** The agent graph, the activity feed with the model's own
  reasoning, and the decision trail show not just what ran but why.
- **It is honest about findings.** Findings are deduped and must cite a validated
  CWE, so the report is not padded with restated duplicates.

## Where REDCELL is weaker

- It is **not a replacement for a skilled human**. It is strongest at breadth and
  tireless enumeration; novel logic bugs and creative chains still need an operator.
- **Output quality tracks the model.** A weak model produces weak runs; the safety
  rails hold, but the findings will be thinner.
- **Crash-resume is Linux-only.** On a Windows worker the engine runs without the
  Postgres checkpointer (it says so in the run log).
- **It assumes the tools it reaches for are installed** in the execution image. The
  shipped image carries the common set and the executor is told what is present,
  but a trimmed image will narrow what it can do.

## Reproducing a run

Point it at a target you are authorized to test, pick a model, and watch the
console. See [ARCHITECTURE.md](ARCHITECTURE.md) for how the orchestrator and
executors fit together and [HARDENING.md](HARDENING.md) for the safety controls.
