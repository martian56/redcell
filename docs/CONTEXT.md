# Context and compaction

A model can only read a limited number of tokens at once. That limit is its context. Every message, tool call and tool output of an agent goes into it, so a long run fills it up. REDCELL shows how full it is for every agent, and makes room before it runs out.

## What you see

**In the chat.** A small ring in the message box shows how much of the main agent's context is in use. Point at it or click it to see the tokens used and the size of the context, the input and output tokens and the cost so far, when the next compaction happens, and the same bar for each sub-agent that is working. The ring changes colour only when a compaction is near.

**In the Agents panel.** Each agent shows its context, tokens, cost, calls and what it is doing now. Sort by tokens, cost or context to see who used the most. The line above the list splits the run into the orchestrator, the sub-agents and other calls, such as helper models and lessons.

**One agent at a time.** Select an agent to open it in the Context panel: its objective, reasoning, tool calls with their output, findings and use. It follows the newest step while the agent works and can be read after it finishes. The address of the page keeps the agent, so a refresh or a shared link opens the same view.

When a provider returns no usage, tokens are estimated from the messages and marked with "About". When the size of a model is not known, only the tokens are shown.

## Automatic compaction

Before each model call REDCELL compares the size of the prompt with a threshold. The default is 80% of the context. That leaves room for the reply, for one round of tool output and for the error of an estimate, and still uses most of what the model offers. On small models the threshold is lower when 80% would not leave enough room for the reply.

It works in two steps:

1. Old tool outputs are shortened. The recorded steps still hold them. If that frees enough room, nothing else happens and no model call is needed.
2. Otherwise the older messages are replaced by a facts section and a summary.

If a provider refuses a prompt because it is too long, REDCELL compacts and tries once more. It also remembers the size the provider named in its error. This is the only automatic trigger for a model whose size is not known.

The orchestrator, every sub-agent and the planner are compacted in the same way.

## What is kept

- The system prompt and the newest messages, word for word. Long results in them are shortened only when the next call would not fit otherwise. A tool call is never separated from its result.
- **Facts**, read from the database and never written by a model: the objective and its state, scope and rules of engagement, the plan, findings, hosts and services, credentials and loot, changes left on the target, your messages and open questions, attached playbooks, open shells and listeners, and saved files.
- **A summary**, written by the run's own model: what was tried and why it failed, what is in progress, decisions and next steps. Its cost is added to the run.

If the summary call fails, the facts are used with the last recorded steps, and the compaction says so.

Each compaction is recorded with its reason, the tokens before and after, the summary and the facts. The chat shows a line such as "Context compacted: 182K to 24K tokens" that opens to the summary. When you asked for it, the chat also shows your request, and says so when there is nothing to compact yet. The Activity panel lists every compaction, including those of sub-agents.

A compacted conversation is what a restarted or continued run starts from. When the saved conversation is not available, the run starts from the last compaction.

## Compacting by hand

Type `/compact` in the chat, or choose **Compact now** in the ring's details. Add what matters to you after the command:

```
/compact keep the notes about the admin panel
```

While a run is active this happens before its next model call. If the orchestrator is waiting for sub-agents, it happens when they report back. When the run is idle it starts right away.

## Settings

Under **Settings > Execution**. A run that is already working follows a change to the first two from its next model call:

| Setting | Default | What it does |
| --- | --- | --- |
| Compact the context automatically | On | When off, compaction happens only on request or when the provider refuses a prompt |
| Compact at | 80% | The threshold. The API accepts 40 to 95 |
| Token limit for one sub-agent | No limit | A sub-agent that reaches it is asked for its report and stops |

## API

- `GET /api/v1/runs/{id}/context`: the main agent's use, the threshold and whether a compaction is waiting
- `GET /api/v1/runs/{id}/compactions`: past compactions with their summaries
- `POST /api/v1/runs/{id}/compact`: ask for a compaction, with an optional `focus`
- `GET /api/v1/runs/{id}/decisions?agentId=ag-1&newest=true`: the steps of one agent. `/events` of a run and `/findings` of a session take `agentId` too
- `/ws/agents/{id}`: live use of each agent of a run
