"""Executor sub-agents: launching them in the background and running their tool loop."""

from __future__ import annotations

import asyncio
import hashlib
import json
from contextvars import ContextVar
from typing import Any

from ...db import session_scope
from ...logs import get_logger
from ...repositories import agents as agents_repo
from ...repositories import shells as shells_repo
from ...repositories import skills as skills_repo
from ...repositories.ids import now_iso
from ...shell_output import persist as persist_shell_output
from ...skills import load_skills, read_section, render_skills, select_skills, shortened_skills, skill_index
from .. import context_window, scope
from ..browser import result_limit as browser_result_limit
from ..engagement import READ_ONLY, is_restricted
from ..kinds import get_kind
from ..llm import LlmClient
from ..tools import EXECUTOR_TOOLS, READ_PLAYBOOK_TOOL
from .decisions import _current_decision
from .support import bad_call_result, not_run_result, parse_tool_args

MAX_EXEC_STEPS = 10
MIN_EXEC_STEPS = 4
MAX_EXEC_STEPS_CAP = 30
MAX_CONCURRENT_EXECUTORS = 3

_COMMAND_RECORD_MAX = 15
_COMMAND_RECORD_WIDTH = 160
_OUTCOME_MAX = 240

_DEDUPE_MIN_LEN = 400

_executor_llm: ContextVar[LlmClient | None] = ContextVar("redcell_executor_llm", default=None)


_WIND_DOWN_TOOLS = {"report", "record_finding", "record_loot", "record_host", "record_entity", "save_file",
                    "record_target_artifact"}
_OBJECTIVE_MET_NOTE = "not run: the run's objective is met and the run is ending"


def _finding_line(title: str, result: Any) -> str:
    if isinstance(result, dict) and result.get("rollup"):
        return f"{title} (not recorded, repeats {', '.join(result.get('covered_by') or [])})"
    if isinstance(result, dict) and result.get("recorded") is False:
        if result.get("id"):
            return f"{title} (not recorded, already on record as {result['id']})"
        return f"{title} (not recorded)"
    if not isinstance(result, dict) or not result.get("id"):
        return title
    if result.get("merged"):
        return f"{title} (merged into {result['id']})"
    return f"{result['id']} {title}"


def _new_finding_id(result: Any) -> str | None:
    if not isinstance(result, dict) or not result.get("recorded") or result.get("merged"):
        return None
    return result.get("id") or None


def _short_outcome(text: Any) -> str | None:
    return " ".join(str(text or "").split())[:_OUTCOME_MAX] or None


def _clamp_exec_steps(value: Any) -> int:
    """Clamp a requested step budget to the allowed range, defaulting when it is not an integer."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return MAX_EXEC_STEPS
    return max(MIN_EXEC_STEPS, min(MAX_EXEC_STEPS_CAP, n))


def _render_command_record(records: list[tuple[str, str]]) -> str:
    """Render the commands an executor ran with their status, oldest first, one line each."""
    if not records:
        return ""
    lines = ["Commands the executor ran (engine record, oldest first, last 15):"]
    for command, status in records[-_COMMAND_RECORD_MAX:]:
        text = " ".join((command or "").split())
        lines.append(f"- [{status}] {text[:_COMMAND_RECORD_WIDTH]}")
    return "\n".join(lines)


def _dedupe_command_output(seen: dict[str, str], command: str, output: str) -> str:
    """Within one executor, collapse a command whose output is byte-identical to one already seen
    into a short pointer back to it, so re-fetching an unchanged page or re-reading the same
    file stops costing a full block of context. Short outputs pass through unchanged."""
    out = output or ""
    if len(out) < _DEDUPE_MIN_LEN:
        return out
    digest = hashlib.sha1(out.encode("utf-8", "replace")).hexdigest()
    prev = seen.get(digest)
    if prev is not None:
        return (
            f"[identical to the output of an earlier command (`{prev}`), {len(out)} bytes, unchanged. "
            "You already have this content above; do not re-fetch or re-read it. If you need a specific "
            "part, grep or slice the saved copy.]"
        )
    first_line = command.strip().splitlines()[0] if command.strip() else command
    seen[digest] = first_line[:80]
    return out


def merge_playbook_names(current: list[str], extra: list[str]) -> list[str]:
    out = list(current)
    seen = {n.lower() for n in out}
    for name in extra:
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def _shorten(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def operator_playbooks_note(names: list[str]) -> str:
    noun = "playbook" if len(names) == 1 else "playbooks"
    return (f"[Operator attached the {noun}: {', '.join(names)}. They load automatically into the "
            "next executor you delegate to, so carry out this instruction with delegate.]")


class ExecutorMixin:
    def _run_playbooks(self) -> list:
        """Enabled playbooks for this run, as loaded at run start, else the file-based set."""
        loaded = getattr(self, "_playbooks", None)
        return list(loaded) if loaded is not None else load_skills()

    def _select_playbooks(self, objective: str, forced_names: Any) -> tuple[list, list[str]]:
        """Pick playbooks for an executor: forced names first, then the best matches for the objective."""
        all_skills = self._run_playbooks()
        forced: list = []
        unknown: list[str] = []
        if isinstance(forced_names, (list, tuple)):
            by_name = {s.name.lower(): s for s in all_skills}
            for raw in forced_names:
                key = str(raw).strip().lower()
                match = by_name.get(key)
                if match is not None:
                    forced.append(match)
                else:
                    unknown.append(str(raw))
        selected = select_skills(objective, self.kind, skills=all_skills, limit=2, targets=self.targets,
                                 boost=get_kind(self.kind).default_skills)
        chosen: list = []
        seen: set[str] = set()
        for skill in [*forced, *selected]:
            if skill.name not in seen:
                seen.add(skill.name)
                chosen.append(skill)
        return chosen, unknown

    async def _accept_operator_playbooks(self, names: Any) -> list[str]:
        """Clean the playbook names attached to an operator message, reloading the run's playbooks
        when one was turned on after the run started."""
        if not isinstance(names, (list, tuple)):
            return []
        wanted = merge_playbook_names([], [str(n).strip() for n in names if str(n).strip()])
        known = {s.name.lower() for s in self._run_playbooks()}
        if any(n.lower() not in known for n in wanted):
            async with session_scope() as s:
                self._playbooks = await skills_repo.effective(s)
        return wanted

    def _take_answered_playbooks(self) -> list[str]:
        """Playbooks that came with an ask_operator answer during the current step."""
        names = list(getattr(self, "_answered_playbooks", None) or [])
        self._answered_playbooks = []
        return names

    def _list_skills(self) -> dict[str, Any]:
        """Skill index filtered to this session's kind, for the orchestrator to choose from."""
        kind = self.kind
        rows = [
            {"name": row["name"], "description": _shorten(row["description"]), "kinds": row["kinds"]}
            for row in skill_index(self._run_playbooks())
            if not row["kinds"] or kind in row["kinds"]
        ]
        return {"kind": kind, "skills": rows}

    def _assign_executor_llm(self) -> LlmClient | None:
        """The next model in round robin order for a new executor, or None when it stays on the primary."""
        llm = self.llm
        if self._llm_rotation != "executors" or llm is None or not llm.fallbacks:
            return None
        slot = self._executor_slot
        self._executor_slot += 1
        client = llm.rotate_to(slot)
        return None if client is llm else client

    def _launch_executor(self, agent_name: str, objective: str, max_steps: Any = None,
                         skills: Any = None, operator_playbooks: list[str] | None = None,
                         task_id: Any = None) -> dict[str, Any]:
        running = [t for t in self._executor_tasks if not t.done()]
        if len(running) >= MAX_CONCURRENT_EXECUTORS:
            return {"at_capacity": True,
                    "note": f"{len(running)} executors already running (max {MAX_CONCURRENT_EXECUTORS}); "
                            "wait for one to finish (call await_executors) before delegating more"}
        budget = _clamp_exec_steps(max_steps)
        if operator_playbooks:
            named = list(skills) if isinstance(skills, (list, tuple)) else []
            skills = [*operator_playbooks, *named]
        chosen, unknown = self._select_playbooks(objective, skills)
        assigned = self._assign_executor_llm()
        plan_task = self._known_task_id(task_id)
        extra = {"objective_id": plan_task} if plan_task else {}
        task = asyncio.create_task(self._run_executor(agent_name, objective, budget, chosen, assigned, **extra),
                                   name=f"executor:{agent_name}")
        self._executor_tasks.add(task)
        task.add_done_callback(self._executor_tasks.discard)
        out: dict[str, Any] = {"launched": agent_name, "objective": objective, "max_steps": budget,
                               "note": "running in the background; its report arrives as a later message"}
        if chosen:
            out["playbooks"] = [s.name for s in chosen]
        if unknown:
            out["unknown_skills"] = unknown
        if assigned is not None:
            out["model"] = f"{assigned.cfg.provider}/{assigned.cfg.model}"
        return out

    def _known_task_id(self, task_id: Any) -> str | None:
        wanted = str(task_id or "").strip()
        return wanted if wanted and any(t.get("id") == wanted for t in self._plan_state()) else None

    async def _run_executor(self, agent_name: str, objective: str, budget: int, skills: list,
                            llm: LlmClient | None = None, objective_id: str | None = None) -> None:
        token = _executor_llm.set(llm)
        try:
            await self._delegate(agent_name, objective, budget, skills, objective_id, keep=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            get_logger("engine.executor").exception("executor %s failed", agent_name)
            await self._keep_report(agent_name, {"executor": agent_name, "summary": f"executor error: {exc}"})
        finally:
            _executor_llm.reset(token)

    async def _forced_closing_report(self, messages: list[dict[str, Any]], agent_name: str) -> str:
        """Ask an executor that ran out of steps for a closing summary, with no tools."""
        messages.append({"role": "user", "content": (
            "You are out of steps and have not reported. Summarise in plain prose what you did, "
            "what you found, and what is left to do. Do not call any tool.")})
        msg, _ = await self._complete_in_context(messages, [], source=agent_name)
        return str(msg.get("content") or "").strip()

    def _drain_reports(self) -> list[dict[str, Any]]:
        reports = self._executor_reports
        self._executor_reports = []
        self._used_reports = [*(getattr(self, "_used_reports", None) or []),
                              *(r["id"] for r in reports if r.get("id"))]
        reports = [{k: v for k, v in r.items() if k not in ("id", "at")} for r in reports]
        if reports and hasattr(self, "_objective_watch"):
            self._objective_watch(json.dumps(reports, default=str))
        return reports

    async def _wait_executors(self) -> tuple[bool, set[asyncio.Task]]:
        """Wait for the running executors. Returns early, with the ones still running, when the operator writes."""
        wake = self._wake_event()
        woken = False
        pending = {t for t in self._executor_tasks if not t.done()}
        while pending and not woken:
            waiter = asyncio.ensure_future(wake.wait())
            try:
                await asyncio.wait({waiter, *pending}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if not waiter.done():
                    waiter.cancel()
            woken = wake.is_set()
            pending = {t for t in pending if not t.done()}
        wake.clear()
        return woken, pending

    async def _await_executors(self) -> dict[str, Any]:
        woken, pending = await self._wait_executors()
        reports = self._drain_reports()
        out: dict[str, Any] = {"executor_reports": reports} if reports else {}
        if reports:
            roster = await self._findings_roster()
            if roster:
                out["recorded_findings"] = roster
        if woken and pending:
            out["note"] = (f"an operator message arrived; {len(pending)} executor(s) are still running "
                           "in the background")
        elif not reports:
            out["note"] = "no executor reports pending"
        return out

    async def _executor_preamble(self, agent_name: str, objective: str,
                                 skills: list | None) -> list[dict[str, Any]]:
        exec_system = self._kindspec.executor_system(agent_name, objective)
        messages = [
            {"role": "system", "content": exec_system},
            {"role": "system", "content": self._untrusted_directive()},
        ]
        tools_present = await self._available_tools()
        if tools_present:
            messages.append({
                "role": "system",
                "content": (
                    f"Installed tools in this environment: {tools_present}. Call them directly rather "
                    "than reimplementing what they do; do not waste steps checking whether they exist."
                ),
            })
        context = await self._delegate_context()
        if context:
            messages.append({"role": "user", "content": context})
        knowledge = await self._executor_knowledge(agent_name, objective) if hasattr(
            self, "_executor_knowledge") else ""
        if knowledge:
            messages.append({"role": "user", "content": knowledge})
        if skills:
            playbooks = render_skills(skills)
            if playbooks:
                messages.append({"role": "system", "content": playbooks})
                await self._event(agent_name, "steer",
                                  "loaded playbooks: " + ", ".join(s.name for s in skills))
        constraints = self._engagement_constraints("executor")
        if constraints:
            messages.append({"role": "system", "content": constraints})
        exclusions = getattr(self, "exclusions", None) or []
        if exclusions:
            messages.append({"role": "system", "content": (
                f"Excluded hosts (out of scope, do not touch on any port): {', '.join(exclusions)}. "
                "This holds even when your objective names one of them: leave that part out and say so "
                "in your report.")})
        vpn_note = self._vpn_note() if hasattr(self, "_vpn_note") else None
        if vpn_note:
            messages.append({"role": "system", "content": vpn_note})
        objective = self._objective_executor_note() if hasattr(self, "_objective_executor_note") else None
        if objective:
            messages.append({"role": "system", "content": objective})
        elif (getattr(self, "instruction", None) or "").strip():
            messages.append({"role": "system", "content": (
                f"The operator's instructions for the whole run: {self.instruction.strip()}\n"
                "Your objective is one part of that. Stay inside any limit they set on what to look at, unless "
                "your objective says the operator widened it.")})
        messages.append({"role": "user", "content": (
            "Record concrete results as you find them with record_finding, record_loot, and record_host "
            "(do not wait for the final report). Track anything you put on a target (uploaded files, web "
            "shells, accounts) with record_target_artifact as soon as you create it, and remove it when you "
            "no longer need it. Then call report with a concise summary. Start.")})
        return messages

    def _msf_engagement_block(self, cname: str, cargs: dict[str, Any]) -> str | None:
        """Why a Metasploit tool call is outside the engagement mode, or None when allowed.
        Both the msf_run listener handoff and msf_payload are exploitation and are blocked in the
        restricted modes; a plain msf_run still only blocks on an exploit/post/admin module."""
        if cname == "msf_payload":
            return "payload generation (msfvenom)" if is_restricted(self._engagement_mode) else None
        if cname != "msf_run":
            return None
        if (why := scope.engagement_block_msf(str(cargs.get("module", "")), self._engagement_mode)):
            return why
        uses_listener = bool(cargs.get("use_listener")) or cargs.get("listener_port") is not None
        if uses_listener and is_restricted(self._engagement_mode):
            return "a Metasploit reverse-shell handoff to a REDCELL listener"
        return None

    async def _guardrail_refusal(self, agent_name: str, cname: str, cargs: dict[str, Any]) -> str | None:
        """Why the scope or the engagement mode refuses an executor's tool call, or None."""
        if cname == "run_command" or (cname == "mobile" and str(cargs.get("action", "")) == "shell"):
            cmd = str(cargs.get("command") or "") if cname == "mobile" else cargs.get("command", "")
            if scope.is_destructive(cmd):
                await self._event(agent_name, "tool", f"blocked destructive command: {cmd[:80]}")
                return "blocked: the scope guardrail refused a destructive command"
            if (why := scope.engagement_block(cmd, self._engagement_mode)):
                return await self._engagement_refuse(agent_name, cmd, why)
            blocked = await self._command_scope_block(cmd)
            return blocked["error"] if blocked else None
        if cname == "shell_exec":
            return await self._foothold_block(cname, agent_name, "executor")
        if (why := self._msf_engagement_block(cname, cargs)):
            return await self._engagement_refuse(
                agent_name, str(cargs.get("module") or cargs.get("payload") or ""), why)
        return None

    async def _target_refusal(self, agent_name: str, cname: str, cargs: dict[str, Any]) -> dict[str, Any] | None:
        """The refusal a tool would give for its target once it runs, looked up before the operator is asked."""
        if cname in ("nmap_scan", "nuclei_scan", "web_discover"):
            target = str(cargs.get("url" if cname == "web_discover" else "target") or "").strip()
            return await self._scope_block(target) if target else None
        if cname == "osint_subdomains":
            domain = str(cargs.get("domain") or "").strip()
            excluded = scope.is_excluded(domain, await self._current_exclusions())
            return await self._scope_block(domain) if excluded else None
        if cname == "msf_run":
            return await self._msf_target_block(cargs)
        if cname == "shell_exec":
            return await self._shell_exec_block(cargs)
        if cname == "mobile":
            return await self._mobile_block(cargs)
        if cname == "browser_open":
            return await self._browser_open_block(str(cargs.get("url") or ""), await self._current_exclusions())
        if cname == "browser_eval":
            if self._engagement_mode == READ_ONLY:
                return {"error": await self._engagement_refuse(agent_name, cname, "running scripts in the page")}
            if (blocked := await self._eval_page_block()) is not None:
                return blocked
            return await self._exclusion_block(str(cargs.get("expression") or ""))
        return None

    async def _interception_refusal(self, agent_name: str, agent_id: str, cname: str,
                                    cargs: dict[str, Any]) -> dict[str, Any] | None:
        asked = False

        async def before_asking() -> dict[str, Any] | None:
            nonlocal asked
            asked = True
            return await self._target_refusal(agent_name, cname, cargs)

        blocked = await self._intercept_tool(cname, cargs, agent_id=agent_id, source=agent_name,
                                             before_asking=before_asking)
        if blocked is not None:
            return blocked
        if getattr(self, "_objective_met", False) and cname not in _WIND_DOWN_TOOLS:
            return {"error": _OBJECTIVE_MET_NOTE}
        if not asked:
            return None
        return await self._exclusion_block(cargs.get("command", "")) if cname == "run_command" else None

    async def _delegate(self, agent_name: str, objective: str, budget: int = MAX_EXEC_STEPS,
                        skills: list | None = None, objective_id: str | None = None,
                        keep: bool = False) -> dict[str, Any]:
        """Run an executor to its report. With `keep` the report is stored for the orchestrator before the
        executor is marked done, and the executor stays open when it could not be stored."""
        parent_decision = _current_decision.get()
        async with session_scope() as s:
            agent = await agents_repo.add(s, {"run_id": self.run_id, "name": agent_name, "role": "executor",
                                              "status": "running", "parent_id": self.orch_id,
                                              "action": objective[:80], "calls": 0,
                                              "objective": objective, "objective_id": objective_id,
                                              "findings_count": 0})
            await agents_repo.add_edge(s, self.run_id, self.orch_id, agent.id)
            shell = await shells_repo.create(s, {"session_id": self.session_id, "kind": "tool",
                                                 "label": agent_name, "status": "running", "pty": False})
            agent_id, shell_id = agent.id, shell.id
        status, outcome = "failed", None
        meter = context_window.agent_meter.set(
            context_window.AgentMeter(agent_id=agent_id, name=agent_name, role="executor"))
        try:
            report = await self._delegate_steps(agent_name, objective, budget, skills, agent_id, shell_id,
                                                parent_decision)
            stored = not keep or await self._keep_report(agent_name, report, agent_id)
            status, outcome = ("done", _short_outcome(report.get("summary"))) if stored else ("running", None)
            return report
        except asyncio.CancelledError:
            status, outcome = "idle", agents_repo.STOPPED_EARLY
            raise
        except Exception as exc:
            outcome = _short_outcome(exc) or type(exc).__name__
            raise
        finally:
            context_window.agent_meter.reset(meter)
            try:
                async with session_scope() as s:
                    await agents_repo.update(s, agent_id, status=status, outcome=outcome,
                                             finished_at=None if status == "running" else now_iso())
                    await persist_shell_output(self.bus, s, shell_id)
                    await shells_repo.set_status(s, shell_id, "idle")
            except Exception:
                get_logger("engine.executor").warning("could not close the tool shell for %s", agent_name,
                                                      exc_info=True)

    async def _count_finding(self, agent_id: str, recorded: set[str], result: Any) -> None:
        finding_id = _new_finding_id(result)
        if finding_id is None or finding_id in recorded:
            return
        recorded.add(finding_id)
        async with session_scope() as s:
            await agents_repo.update(s, agent_id, findings_count=len(recorded))

    async def _delegate_steps(self, agent_name: str, objective: str, budget: int, skills: list | None,
                              agent_id: str, shell_id: str, parent_decision: str | None) -> dict[str, Any]:
        await self._event(agent_name, "steer", f"delegated: {objective}")
        assigned = _executor_llm.get()
        if assigned is not None:
            await self._event(agent_name, "steer",
                              f"model rotation: using {assigned.cfg.provider}/{assigned.cfg.model}")

        messages = await self._executor_preamble(agent_name, objective, skills)
        tools = [*EXECUTOR_TOOLS, READ_PLAYBOOK_TOOL] if skills and shortened_skills(skills) else EXECUTOR_TOOLS
        report: dict[str, Any] = {}
        outputs: list[str] = []
        findings_here: list[str] = []
        recorded: set[str] = set()
        command_records: list[tuple[str, str]] = []
        seen: dict[str, str] = {}
        calls = 0
        interrupted = False
        for i in range(budget):
            await self._gate()
            if await self._stopped():
                break
            spent = self._over_agent_cap()
            if spent:
                await self._event(agent_name, "steer", f"reached the limit of {spent:,} tokens for one agent; "
                                                       "asking for its report")
            if spent or i == budget - 1:
                messages.append({"role": "user", "content": (
                    f"{'Token' if spent else 'Step'} budget reached. Call report now with a concise summary of what you found "
                    "and any finding.")})
            history = messages
            msg, messages = await self._complete_in_context(history, tools, source=agent_name)
            if messages is not history:
                seen.clear()
            messages.append(self._assistant_msg(msg))
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                if msg.get("content"):
                    report = {"summary": msg["content"][:600]}
                break
            stop = False
            thought = str(msg.get("content") or "").strip()
            for idx, call in enumerate(tool_calls):
                cname = call["name"]
                cargs, problem = parse_tool_args(call["arguments"])
                if getattr(self, "_objective_met", False) and cname not in _WIND_DOWN_TOOLS:
                    messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                     "content": _OBJECTIVE_MET_NOTE})
                    continue
                dec_id = await self._decision_open(
                    agent_name, cname, call["arguments"] if problem else cargs, intent=objective,
                    rationale=str(cargs.get("rationale") or "").strip() or thought,
                    parent_id=parent_decision,
                    tokens=int(msg.get("usage_tokens") or 0) if idx == 0 else 0,
                )
                dec_token = _current_decision.set(dec_id)
                mark = len(messages)
                step_result: Any = None
                step_outcome: str | None = None
                try:
                    if problem:
                        step_result = not_run_result(cname, problem)
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": json.dumps(step_result)})
                        continue
                    refused = await self._guardrail_refusal(agent_name, cname, cargs)
                    if refused is None:
                        step_result = await self._interception_refusal(agent_name, agent_id, cname, cargs)
                        refused = step_result["error"] if step_result else None
                    if refused is not None:
                        if cname in ("run_command", "shell_exec"):
                            command_records.append((str(cargs.get("command", "")), "blocked"))
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": refused})
                        continue
                    if cname == "run_command":
                        cmd = cargs.get("command", "")
                        cmd_hosts = scope.hosts_in_command(cmd)
                        for h in cmd_hosts[:1]:
                            await self._governor_acquire(h, source=agent_name)
                        calls += 1
                        async with session_scope() as s:
                            await agents_repo.update(s, agent_id, action=cmd[:80], calls=calls)
                        rationale = str(cargs.get("rationale") or "").strip()
                        if rationale:
                            await self._event(agent_name, "thought", rationale)
                        await self._event(agent_name, "tool", f"$ {cmd}")
                        res = await self._exec(cmd, on_output=lambda line: self._shell_out(shell_id, line))
                        outputs.append(f"$ {cmd}\n{res.output}")
                        command_records.append(
                            (cmd, "interrupted" if self._was_interrupted(res) else f"exit {res.exit_code}"))
                        for h in cmd_hosts[:1]:
                            self._governor_check_backoff(h, res.output or "")
                        output = res.output or ""
                        shown, note = await self._clip_output(output)
                        tool_content = _dedupe_command_output(seen, cmd, output)
                        if tool_content == output:
                            tool_content = shown
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": self._frame_output(tool_content, note)})
                        if res.exit_code == 0:
                            await self._record_coverage_for_command(cmd)
                            await self._track_uploads(cmd, agent_name)
                        await self._capture_traffic("run_command", cargs, {"output": res.output})
                        if self._was_interrupted(res):
                            interrupted = True
                            break
                    elif cname == "read_playbook":
                        res = read_section(skills or [], cargs.get("playbook"), cargs.get("section"),
                                           cargs.get("offset"))
                        await self._event(agent_name, "tool", " ".join(
                            f"[{cname}] {cargs.get('playbook') or ''} {cargs.get('section') or ''}".split())[:200])
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": json.dumps(res, ensure_ascii=False)})
                    elif cname == "report":
                        fnd = cargs.get("finding")
                        if fnd:
                            rec = await self._record_finding({**fnd, "status": fnd.get("status", "candidate")})
                            if rec.get("error"):
                                step_result, step_outcome = rec, "error"
                                messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                                 "content": json.dumps(rec)})
                                continue
                            if fnd.get("title"):
                                findings_here.append(_finding_line(fnd["title"], rec))
                            await self._count_finding(agent_id, recorded, rec)
                        if not cargs:
                            messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                             "content": json.dumps({"error": "the report was empty"})})
                        report = cargs
                        stop = True
                    elif cname.startswith("browser_"):
                        calls += 1
                        label = str(cargs.get("url") or cargs.get("selector") or cargs.get("expression")
                                    or cargs.get("url_contains") or "").strip()[:200]
                        if cname == "browser_open" and cargs.get("url"):
                            await self._governor_acquire(cargs["url"], source=agent_name)
                        async with session_scope() as s:
                            await agents_repo.update(s, agent_id, action=f"{cname} {label}".strip()[:80], calls=calls)
                        await self._event(agent_name, "tool", f"[browser] {cname} {label}".strip())
                        res = await self._dispatch_browser(cname, cargs)
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": self._wrap_untrusted(
                                             json.dumps(res)[:browser_result_limit(cname)])})
                        if cname == "browser_open" and res.get("ok"):
                            await self._record_coverage_for_url("browser_open", cargs.get("url", ""))
                        if cname == "browser_open":
                            await self._capture_traffic("browser_open", cargs, res)
                    elif cname in ("nmap_scan", "nuclei_scan", "web_discover", "msf_search", "msf_run",
                                   "msf_payload", "scan_secrets", "osint_subdomains"):
                        calls += 1
                        label = str(cargs.get("target") or cargs.get("url") or cargs.get("query")
                                    or cargs.get("module") or cargs.get("path") or cargs.get("domain") or "")[:60]
                        tool_target = cargs.get("target") or cargs.get("url") or ""
                        if tool_target and cname in ("nmap_scan", "nuclei_scan", "web_discover"):
                            await self._governor_acquire(tool_target, source=agent_name)
                        async with session_scope() as s:
                            await agents_repo.update(s, agent_id, action=f"{cname} {label}".strip()[:80], calls=calls)
                        await self._event(agent_name, "tool", f"[{cname}] {label}".strip())
                        res = await self._dispatch_toolset(cname, cargs)
                        if tool_target:
                            self._governor_check_backoff(tool_target, json.dumps(res))
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": await self._clip_result(res)})
                        if not res.get("error") and not res.get("interrupted"):
                            target = cargs.get("target") or cargs.get("url") or ""
                            if target:
                                await self._record_coverage_for_url(cname, target)
                        await self._capture_traffic(cname, cargs, res)
                    elif cname == "shell_exec":
                        calls += 1
                        async with session_scope() as s:
                            await agents_repo.update(s, agent_id, action=f"shell {str(cargs.get('command',''))[:70]}".strip(), calls=calls)
                        res = await self._shell_exec(cargs, source=agent_name)
                        if res.get("error"):
                            sh_status = "blocked" if "blocked" in res["error"] else "error"
                        elif res.get("interrupted") or res.get("timedOut"):
                            sh_status = "interrupted"
                        else:
                            sh_status = f"exit {res.get('exitCode', 0)}"
                        command_records.append((str(cargs.get("command", "")), sh_status))
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": self._wrap_untrusted(json.dumps(res))})
                        if res.get("interrupted"):
                            interrupted = True
                            break
                    elif cname == "mobile":
                        calls += 1
                        action = str(cargs.get("action", ""))
                        label = f"{action} {str(cargs.get('package') or cargs.get('command') or '')}".strip()
                        async with session_scope() as s:
                            await agents_repo.update(s, agent_id, action=f"[device] {label}"[:80], calls=calls)
                        await self._event(agent_name, "tool", f"[device] {label}".strip())
                        res = await self._mobile(cargs)
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": await self._clip_result(res)})
                    elif cname in ("record_finding", "record_loot", "record_host", "record_entity",
                                   "save_file", "load_file", "list_shells", "show_to_operator",
                                   "record_target_artifact"):
                        res = await self._run_tool(cname, cargs)
                        if cname == "record_finding" and cargs.get("title"):
                            findings_here.append(_finding_line(cargs["title"], res))
                        if cname == "record_finding":
                            await self._count_finding(agent_id, recorded, res)
                        if cname in ("save_file", "load_file"):
                            await self._event(agent_name, "tool", f"[{cname}] {cargs.get('path') or cargs.get('name', '')}")
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": json.dumps(res)[:800]})
                except asyncio.CancelledError:
                    step_outcome = "interrupted"
                    raise
                except Exception as exc:
                    step_result, step_outcome = {"error": str(exc)}, "error"
                    failure = bad_call_result(cname, exc)
                    if failure is None:
                        raise
                    get_logger("engine.executor").warning("%s failed for %s", cname, agent_name, exc_info=True)
                    if len(messages) == mark:
                        step_result = failure
                        messages.append({"role": "tool", "tool_call_id": call["id"], "name": cname,
                                         "content": json.dumps(failure)})
                finally:
                    _current_decision.reset(dec_token)
                    if len(messages) > mark and messages[-1].get("role") == "tool":
                        note = self._caught_shells_note()
                        if note:
                            messages[-1]["content"] = (messages[-1].get("content") or "") + note
                    if step_result is None:
                        if cname == "report":
                            step_result = str(report.get("summary") or "")
                        elif len(messages) > mark:
                            step_result = messages[-1].get("content") or ""
                        else:
                            step_result = ""
                    if interrupted:
                        step_outcome = "interrupted"
                    await self._decision_close(dec_id, step_result, outcome=step_outcome)
            if stop or interrupted or spent or getattr(self, "_objective_met", False):
                break

        if interrupted:
            await self._event(agent_name, "steer", "interrupted by operator; returning to the orchestrator")
        elif not report and not await self._stopped():
            closing = await self._forced_closing_report(messages, agent_name)
            if closing:
                report = {"summary": closing}

        summary = report.get("summary") or f"ran {calls} command(s); no explicit summary"
        output_tail = ("\n".join(outputs))[-1800:]
        await self._event(agent_name, "steer", "executor done: " + str(summary)[:120])
        return {"executor": agent_name, "summary": summary, "commands_run": calls,
                "findings": findings_here,
                "commands_record": _render_command_record(command_records),
                "output_tail": self._wrap_untrusted(output_tail) if output_tail else ""}
