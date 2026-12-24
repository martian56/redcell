"""Simulator: the default (sim) live producer. Publishes events, chat questions,
and shell output onto the bus every tick while a run is 'running', using the same
channels as the live engine (runner.py)."""

from __future__ import annotations

import asyncio
import json
import random

from .. import steer
from ..bus import Bus, agents_channel, chat_channel, shell_channel
from ..db import session_scope
from ..model_caps import caps
from ..repositories import agents as agents_repo
from ..repositories import chat as chat_repo
from ..repositories import compactions as compactions_repo
from ..repositories import runs as runs_repo
from ..repositories import settings as settings_repo
from ..repositories import shells as shells_repo
from ..schemas import ExecutionSettings
from .context_window import context_policy
from .run.compaction import (
    AUTO,
    COMPACTION_EVENT,
    FACTS,
    MANUAL,
    agent_usage_payload,
)

EVENT_TEMPLATES = [
    ("web-exploit", "tool", 'sqlmap -u ".../search?q=1" --batch --dump'),
    ("recon", "net", "httpx: 12 new endpoints discovered"),
    ("auth-tester", "tool", "jwt_tool: testing alg=none bypass"),
    ("idor-hunter", "net", "enumerating /api/v2/orders/{id}"),
    ("web-exploit", "finding", "candidate: reflected XSS in /search echo"),
    ("orchestrator", "steer", "reprioritizing: focus on auth surface"),
    ("listener", "net", "heartbeat from session #3 (10.0.3.9)"),
]

SHELL_LINES = {
    "reverse": [
        "root@web-01:/var/www/app# ls -la",
        "total 48  drwxr-xr-x 6 www-data www-data 4096 config/",
        "root@web-01:/var/www/app# id",
        "uid=0(root) gid=0(root) groups=0(root)",
    ],
    "tool": [
        "[INFO] testing connection to the target URL",
        "[INFO] parameter 'q' is 'MySQL error-based' injectable",
        "available databases [4]: acme_prod, information_schema, mysql, sys",
    ],
    "interactive": [
        "operator@kali:~/sessions/acme$ ls loot/",
        "creds.txt  users_dump.csv  jwt_forged.txt",
    ],
}

SIM_START_TOKENS = 18_000
SIM_KEPT_SHARE = 0.12
SIM_SUMMARY = "This run is simulated, so there is no real conversation to summarise."

AGENT_QUESTIONS = [
    ("web-01 is SSH-reachable with creds recovered from loot. Pivot to the internal 10.0.0.0/16 network?",
     ["Yes, pivot", "Stay external", "Ask me later"]),
    ("The SQLi on /api/v2/search can dump the full users table (1284 rows). Proceed with the dump?",
     ["Dump users", "Prove it with 1 row", "Skip"]),
    ("Found an admin panel at /admin behind basic auth. Try the recovered credentials there?",
     ["Yes", "No"]),
]


class Simulator:
    def __init__(self, bus: Bus, tick_sec: float = 2.5) -> None:
        self.bus = bus
        self.tick_sec = tick_sec

    async def run_one(self, run_id: str) -> None:
        async with session_scope() as s:
            run = await runs_repo.get(s, run_id)
            if run is None:
                return
            session_id = run.session_id
        tick = 0
        shell_cursor: dict[str, int] = {}
        await asyncio.sleep(0.5)
        while True:
            async with session_scope() as s:
                run = await runs_repo.get(s, run_id)
                status = run.status if run else "stopped"
            if status in ("stopped", "completed") or run is None:
                return
            if status == "paused":
                await asyncio.sleep(self.tick_sec)
                continue

            tick += 1
            try:
                await self._emit_event(run_id)
                await self._book_call(run_id)
                await self.compact(run_id, only_when_due=True)
                if tick % 9 == 0:
                    await self._ask_question(run_id)
                await self._emit_shells(session_id, shell_cursor)
            except Exception:
                pass
            await asyncio.sleep(self.tick_sec)

    async def _root(self, s, run_id: str):
        agent = await agents_repo.root(s, run_id)
        return agent or await agents_repo.add(s, {"run_id": run_id, "name": "orchestrator", "role": "root",
                                                  "status": "running", "action": "planning", "calls": 0})

    async def _book_call(self, run_id: str) -> None:
        used, reply, cost = random.randint(3_000, 20_000), random.randint(200, 2_000), random.uniform(0.004, 0.03)
        async with session_scope() as s:
            await runs_repo.set_meters(s, run_id, used + reply, cost, int(self.tick_sec),
                                       input_delta=used, output_delta=reply)
            run = await runs_repo.get(s, run_id)
            agent = await self._root(s, run_id)
            held = (agent.context_tokens or SIM_START_TOKENS) + random.randint(800, 5_000)
            agent = await agents_repo.book_usage(
                s, agent.id, input_tokens=used, output_tokens=reply, cost_usd=cost,
                context={"tokens": held, "window": caps(run.provider or "", run.model).context, "estimated": True,
                         "model": run.model})
            payload = agent_usage_payload(agent)
        await self.bus.publish_json(agents_channel(run_id), payload)

    async def compact(self, run_id: str, only_when_due: bool = False) -> None:
        asked = await steer.take_compact(run_id)
        async with session_scope() as s:
            run = await runs_repo.get(s, run_id)
            cfg = await settings_repo.get(s)
            agent = await agents_repo.root(s, run_id)
            if agent is None or not agent.context_tokens:
                return
            policy = context_policy(run.provider or "", run.model, ExecutionSettings(**(cfg.execution or {})))
            before = agent.context_tokens
            due = policy.trigger is not None and before >= policy.trigger
            if asked is None and not (only_when_due and due):
                return
            trigger = AUTO if asked is None else MANUAL
            after = int(before * SIM_KEPT_SHARE)
            row = await compactions_repo.create(s, {
                "run_id": run_id, "session_id": run.session_id, "agent_id": agent.id, "agent": agent.name,
                "trigger": trigger, "method": FACTS, "focus": (asked or {}).get("focus") or None,
                "model": run.model, "tokens_before": before, "tokens_after": after, "window": policy.window,
                "messages_dropped": 0, "summary": SIM_SUMMARY, "facts": ""})
            agent = await agents_repo.book_usage(
                s, agent.id, compactions=1,
                context={"tokens": after, "window": policy.window, "estimated": True, "model": run.model})
            payload = agent_usage_payload(agent)
            text = json.dumps({"id": row.id, "agentId": agent.id, "agent": agent.name, "before": before,
                               "after": after, "window": policy.window, "trigger": trigger, "method": FACTS})
        await self.bus.publish_json(agents_channel(run_id), payload)
        from .. import events as events_bus
        await events_bus.emit(self.bus, run_id, payload["name"], COMPACTION_EVENT, text)

    async def _emit_event(self, run_id: str) -> None:
        source, typ, text = random.choice(EVENT_TEMPLATES)
        from .. import events as events_bus
        await events_bus.emit(self.bus, run_id, source, typ, text)

    async def _ask_question(self, run_id: str) -> None:
        text, options = random.choice(AGENT_QUESTIONS)
        async with session_scope() as s:
            msg = await chat_repo.create(s, run_id, "assistant", text, options)
            payload = {"id": msg.id, "runId": run_id, "role": "assistant",
                       "text": text, "options": options, "ts": msg.ts}
        await self.bus.publish_json(chat_channel(run_id), payload)

    async def _emit_shells(self, session_id: str, cursor: dict[str, int]) -> None:
        async with session_scope() as s:
            running = [sh for sh in await shells_repo.list_for_session(s, session_id)
                       if sh.status == "running"]
        for sh in running:
            lines = SHELL_LINES.get(sh.kind) or SHELL_LINES["tool"]
            i = cursor.get(sh.id, 0)
            cursor[sh.id] = i + 1
            await self.bus.publish(shell_channel(sh.id), lines[i % len(lines)] + "\r\n")
