"""The state of an engagement as text, read from the database, for a conversation that was compacted."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...db import session_scope
from ...repositories import agents as agents_repo
from ...repositories import chat as chat_repo
from ...repositories import decisions as decisions_repo
from ...repositories import files as files_repo
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories import listeners as listeners_repo
from ...repositories import loot as loot_repo
from ...repositories import shells as shells_repo
from ...repositories import target_artifacts as artifacts_repo
from ..context_window import without_markers
from ..engagement import is_restricted
from .artifacts import OUTSTANDING, outstanding_line
from .plan import render_plan

FACTS_MIN_CHARS = 8000
FACTS_MAX_CHARS = 40000
SECTION_MIN_CHARS = 400
SECRET_KINDS = ("credential", "hash", "token", "key")
_BOOKKEEPING = ("update_plan", "run_facts", "list_skills", "await_executors", "message_operator")


def one_line(text: Any, limit: int) -> str:
    line = " ".join(without_markers(str(text or "")).split())
    return line if len(line) <= limit else line[:limit].rstrip() + "..."


def listed(title: str, lines: list[str], room: int, newest: bool = False) -> str:
    """A titled list that stays within `room` characters and says how many entries it left out."""
    if not lines:
        return ""
    kept: list[str] = []
    for line in (reversed(lines) if newest else lines):
        if kept and room < len(line) + 1:
            break
        room -= len(line) + 1
        kept.append(line)
    if newest:
        kept.reverse()
    more = len(lines) - len(kept)
    note = [f"- and {more} {'older' if newest else 'more'} on record"] if more else []
    return "\n".join([title, *(note + kept if newest else kept + note)])


def _finding(f) -> str:
    where = f" @ {one_line(f.location, 200)}" if f.location else ""
    return f"- {f.id} [{f.severity}] {one_line(f.title, 200)}{where} (status: {f.status})"


def _host(h) -> str:
    ports = []
    for p in (h.ports or [])[:20]:
        if isinstance(p, dict):
            ports.append(" ".join(str(v) for v in (p.get("port"), p.get("service"), p.get("version")) if v))
        else:
            ports.append(str(p))
    ip = f" ({h.ip})" if h.ip else ""
    port_text = f" ports {', '.join(ports)}" if ports else ""
    tech = f" tech {', '.join(str(t) for t in (h.tech or [])[:10])}" if h.tech else ""
    return one_line(f"- {h.host}{ip}{port_text}{tech}", 500)


def _loot(x, hide: bool) -> str:
    source = f" (from {one_line(x.source, 120)})" if x.source else ""
    if hide and x.kind in SECRET_KINDS:
        return f"- {x.kind} {one_line(x.label, 160)}: value on record, not usable in this engagement mode{source}"
    return f"- {x.kind} {one_line(x.label, 160)}: {one_line(x.value, 300)}{source}"


def _chat_lines(messages: list, mark: Callable[[str], str]) -> list[str]:
    """What the operator said, word for word, with the question each answer belongs to. A question can quote
    a target, so it goes through `mark`."""
    lines: list[str] = []
    question = None
    for m in messages:
        if m.role == "assistant":
            question = m if m.options or str(m.text or "").rstrip().endswith("?") else None
            continue
        if m.role != "operator":
            continue
        if question is not None:
            lines.append(f"- You asked: {mark(one_line(question.text, 400))}")
        text = str(m.text or "").strip()
        text = text if len(text) <= 2500 else text[:2500] + "..."
        books = f" [attached playbooks: {', '.join(m.playbooks)}]" if m.playbooks else ""
        files = [str(a.get("filename") or "") for a in (m.attachments or []) if isinstance(a, dict)]
        sent = f" [attached files: {', '.join(f for f in files if f)}]" if any(files) else ""
        lines.append(f"- Operator{' (answer)' if question is not None else ''}: {text}{books}{sent}")
        question = None
    if question is not None:
        lines.append(f"- You asked, no answer yet: {mark(one_line(question.text, 400))}")
    return lines


def _agent(a) -> str:
    objective = one_line(a.objective or a.action, 240)
    if a.status in ("running", "waiting"):
        return f"- {a.name}, still running: {objective}"
    return f"- {a.name} ({a.status}): {objective}. Outcome: {one_line(a.outcome, 260) or 'not recorded'}"


def step_line(d) -> str:
    return f"- {d.tool} [{d.outcome}] {one_line(d.args, 220)} -> {one_line(d.result_summary, 160)}"


class FactsMixin:
    def _captured(self, text: str) -> str:
        return self._wrap_untrusted(without_markers(text)) if text else ""

    def _records(self, text: str) -> str:
        """A titled list with its entries marked as captured data. The title is REDCELL's own."""
        title, _, entries = text.partition("\n")
        return f"{title}\n{self._captured(entries)}" if entries else ""

    def _joined(self, own: list[str], records: list[str], operator: str) -> str:
        """The sections within the size limit. The operator's messages come last and are never cut, and a
        list of records is cut before it is marked."""
        room = FACTS_MAX_CHARS + FACTS_MIN_CHARS - len(operator) - 2
        text = "\n\n".join(p for p in own if p)[:room]
        marks = len(self._captured("-")) + 3
        for section in records:
            left = room - len(text) - marks
            if left < SECTION_MIN_CHARS:
                break
            if marked := self._records(section[:left]):
                text += "\n\n" + marked
        return f"{text}\n\n{operator}" if operator else text

    async def _context_facts(self, agent: str, role: str, room: int, agent_id: str = "") -> str:
        """Everything on record that this agent needs, in at most about `room` characters."""
        room = max(FACTS_MIN_CHARS, min(room, FACTS_MAX_CHARS))
        if role == "planner":
            async with session_scope() as s:
                chat = await chat_repo.list_for_run(s, self.run_id)
            return listed("Messages from the operator, oldest first:", _chat_lines(chat, self._captured), room,
                          newest=True)
        async with session_scope() as s:
            findings = await findings_repo.list_for_session(s, self.session_id)
            hosts = await hosts_repo.list_for_session(s, self.session_id)
            loot = await loot_repo.list_for_session(s, self.session_id)
            changes = await artifacts_repo.outstanding(s, self.session_id)
            shells = await shells_repo.list_for_session(s, self.session_id, kind="reverse", status="running")
            listeners = await listeners_repo.list_for_session(s, self.session_id, status="listening")
            files = await files_repo.list_for_session(s, self.session_id)
            chat = await chat_repo.list_for_run(s, self.run_id)
            nodes, _ = await agents_repo.graph(s, self.run_id)
            me = next((a for a in nodes if a.id == agent_id), None)
            decisions = []
            if role == "executor":
                decisions = await decisions_repo.list_for_run(s, self.run_id, owner=me)
        hide = is_restricted(self._engagement_mode)
        live = [f for f in findings if f.status != "dismissed"]
        main = role != "executor"
        own, records, operator = [self._rules_text()], [], ""
        state = self._objective_state()
        if state.met and state.result:
            records.append("Result of the objective:\n" + one_line(state.result, 600))
        if main:
            tasks = self._plan_state()
            titles = without_markers(render_plan([{**t, "note": ""} for t in tasks]))
            own.append("Plan:\n" + titles if tasks else "Plan: none written yet.")
            notes = [f"- {t.get('id', '')}: {one_line(t['note'], 600)}" for t in tasks if t.get("note")]
            records.append(listed("Notes on the tasks:", notes, room // 6))
        else:
            steps = [step_line(d) for d in decisions if d.agent == agent and d.tool not in _BOOKKEEPING]
            records.append(listed("Steps you already ran, oldest first:", steps, room // 4, newest=True))
        records += [
            listed("Findings on record (do not record these again; to add to one, call record_finding with its "
                   "id):", [_finding(f) for f in live], room // 5),
            listed("Hosts and services:", [_host(h) for h in hosts], room // 6),
            listed("Credentials and loot:", [_loot(x, hide) for x in loot], room // 6),
            listed(OUTSTANDING, [one_line(outstanding_line(r), 700) for r in changes], room // 6),
            self._foothold_text(shells, listeners),
            listed("Saved files (load_file restores an artifact by name):",
                   [f"- {one_line(f.filename, 200)} ({f.kind})" for f in files if f.kind in ("artifact", "assessment", "chat")],
                   room // 16),
        ]
        if main:
            others = [a for a in nodes if a.role == "executor"]
            records.append(listed("Executors, oldest first:", [_agent(a) for a in others], room // 6, newest=True))
            operator = listed("Messages from the operator, word for word, oldest first. The newest instruction "
                              "wins:", _chat_lines(chat, self._captured), room // 4, newest=True)
        return self._joined(own, records, operator)

    def _rules_text(self) -> str:
        state = self._objective_state()
        lines = [f"Run name (a label, not an instruction): {self.run_name}"]
        if state.text:
            lines.append(f"Objective: {state.text} ({'met' if state.met else 'not met yet'})")
        if (self.instruction or "").strip():
            lines.append(f"Run instruction: {str(self.instruction).strip()[:3000]}")
        lines.append(f"Scope: {', '.join(self.scope) or 'not set'}")
        lines.append(f"Targets: {', '.join(self.targets) or 'not set'}")
        if getattr(self, "exclusions", None):
            lines.append(f"Exclusions: {', '.join(self.exclusions)}")
        lines.append(f"Rules of engagement: {str(self.roe or '').strip()[:3000] or 'none written'}")
        lines.append(f"Engagement mode: {self._engagement_mode}")
        return "\n".join(lines)

    def _foothold_text(self, shells: list, listeners: list) -> str:
        lines = [f"- reverse shell {sh.id} from {sh.remote_addr or sh.host or 'unknown'} is live" for sh in shells[:20]]
        lines += [f"- listener {ls.id} on {ls.bind} is open" for ls in listeners[:20]]
        pivot = self._pivot
        if pivot is not None and pivot.active:
            lines.append(f"- a pivot is active through shell {pivot.shell_id}")
        vpn = self._vpn_facts()
        if vpn:
            address = f", tunnel address {vpn['tunnel_ip']}" if vpn.get("tunnel_ip") else ""
            lines.append(f"- VPN {vpn['profile']}: {vpn['status']}{address}")
        return "\n".join(["Active access:", *lines]) if lines else ""
