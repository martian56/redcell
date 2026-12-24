"""Objective mode: a run with one concrete end condition stops as soon as the orchestrator declares it met."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any

from ...db import session_scope
from ...logs import get_logger
from ...repositories import runs as runs_repo
from ..context_window import side_call
from ..planning.handoff import planning_notes
from .plan import OPEN_STATUSES

OBJECTIVE = "objective"
FULL_ASSESSMENT = "full"
OBJECTIVE_KEY = "objective"
OBJECTIVE_TEXT_MAX = 400
RESULT_MAX = 12000
STEP_MAX = 300
STEPS_SHOWN = 8
TRIED_SHOWN = 8
WIND_DOWN_SECONDS = 20.0
MAX_REMINDERS = 3
NOTES_MAX = 3000

_log = get_logger("engine.objective")

DECIDE_SYSTEM = (
    "You decide how a security run should end. Read the run instruction, the engagement brief and any "
    "planning chat.\n"
    "The run is objective driven when it asks for one concrete result that ends the work once reached: "
    "capture a flag (or a named set of flags such as user and root), prove one named vulnerability, get "
    "access to or a shell on one named host, or answer one specific question.\n"
    "The run is a full assessment when it asks to test, assess or review something broadly, to find "
    "vulnerabilities in general, or lists many goals with no single end point.\n"
    "If they disagree, the run instruction wins, then the brief, then any planning chat. When unsure, choose a "
    "full assessment.\n"
    "Call decide_objective once. For an objective driven run, write the objective as one plain sentence that "
    "says which result to report, for example: Capture the flag shown after buying the hidden Valenflag item "
    "and report its value."
)

DECIDE_TOOL = {
    "type": "function",
    "function": {
        "name": "decide_objective",
        "description": "Record whether this run has one concrete end condition.",
        "parameters": {
            "type": "object",
            "properties": {
                "objective_driven": {"type": "boolean",
                                     "description": "True when the run ends once one concrete result is reached."},
                "objective": {"type": "string",
                              "description": "For an objective driven run, the result to reach and report."},
            },
            "required": ["objective_driven"],
        },
    },
}

OBJECTIVE_MET_TOOL = {
    "type": "function",
    "function": {
        "name": "objective_met",
        "description": ("Declare that this run's objective is met, with the evidence. REDCELL then stops all "
                        "executors, keeps the findings, posts the result to the operator's chat and ends the "
                        "run. Only offered when the run has one concrete objective."),
        "parameters": {
            "type": "object",
            "properties": {
                "result": {"type": "string",
                           "description": ("The result itself, stated first: for a flag the exact flag value, "
                                           "for a host the access gained, for a question the answer.")},
                "steps": {"type": "array", "items": {"type": "string"},
                          "description": "The steps that got there, in order, one short line each."},
            },
            "required": ["result", "steps"],
        },
    },
}

_FLAG_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9_]*(?i:flag|ctf|thm|htb)[A-Za-z0-9_]*|[A-Z]{2,10})"
    r"\{[^{}\s\"'<>;]{3,200}\}")
_HEX_FLAG_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")
_FLAG_FILE_RE = re.compile(r"\b(?:user|root|flag|proof|local)\.txt\b", re.I)

_HEURISTICS = [
    re.compile(r"\b(?:capture|find|get|grab|retrieve|obtain|recover|read|submit|report|return)\b[^.\n]{0,80}?"
               r"\bflags?\b", re.I),
    re.compile(r"\b(?:user|root)\.txt\b", re.I),
    re.compile(r"\b(?:get|obtain|gain|pop|land)\s+(?:a\s+)?(?:root\s+|reverse\s+|remote\s+)?shell\s+on\b", re.I),
    re.compile(r"\b(?:only|single|one)\s+(?:goal|objective|task)\b", re.I),
    re.compile(r"\bstop\s+(?:when|once|as\s+soon\s+as)\b", re.I),
]
_FULL_ASSESSMENT_RE = re.compile(
    r"\b(?:full|complete|comprehensive|broad|thorough|whole|entire|general)\b[^.\n]{0,40}?"
    r"\b(?:assessment|pentest|penetration\s+test|security\s+test|test(?:ing)?|review|audit)\b"
    r"|\b(?:assess|test|review|audit)\s+(?:everything|all\s+of\s+it|the\s+whole)\b", re.I)
_RESULT_BREAK_RE = re.compile(
    r"(?P<marker>(?:^|(?<=[.!?]\s))[ \t]*\d+\.(?=\s))|[.!?](?=\s)|(?=\n)", re.M)
_SENTENCE_RE = re.compile(r"(?:[^.!?\n]|[.!?](?=\S))+[.!?]?")


@dataclass
class ObjectiveState:
    mode: str = FULL_ASSESSMENT
    text: str = ""
    source: str = ""
    met: bool = False
    result: str = ""
    steps: list[str] = field(default_factory=list)
    delivered: bool = False
    closed: bool = False

    @property
    def active(self) -> bool:
        return self.mode == OBJECTIVE and not self.met

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"mode": self.mode, "text": self.text, "source": self.source, "met": self.met}
        if self.met:
            out["result"] = self.result
            out["steps"] = list(self.steps)
            out["delivered"] = self.delivered
            out["closed"] = self.closed
        return out

    @classmethod
    def from_json(cls, raw: Any) -> ObjectiveState | None:
        if not isinstance(raw, dict) or raw.get("mode") not in (OBJECTIVE, FULL_ASSESSMENT):
            return None
        steps = raw.get("steps") if isinstance(raw.get("steps"), list) else []
        return cls(mode=raw["mode"], text=str(raw.get("text") or ""), source=str(raw.get("source") or ""),
                   met=bool(raw.get("met")), result=str(raw.get("result") or ""),
                   steps=[str(s) for s in steps], delivered=bool(raw.get("delivered")),
                   closed=bool(raw.get("closed")))


def _clean(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def clean_result(raw: Any) -> str:
    text = "\n".join(line.rstrip() for line in str(raw or "").splitlines()).strip()
    if len(text) <= RESULT_MAX:
        return text
    kept = text[:RESULT_MAX]
    breaks = [m.end() for m in _RESULT_BREAK_RE.finditer(kept) if not m["marker"]]
    if breaks and breaks[-1] > RESULT_MAX // 2:
        kept = kept[:breaks[-1]]
    else:
        kept = kept[:kept.rfind(" ")] if " " in kept else kept
    kept = kept.rstrip()
    return f"{kept}\n\n[Result shortened: {len(text) - len(kept)} more characters not shown]"


def heuristic_objective(instruction: str | None, brief: str | None) -> str | None:
    """The sentence that states a concrete end condition, from the instruction first and then the brief.
    An instruction that asks for a full assessment wins over an objective found only in the brief."""
    if _FULL_ASSESSMENT_RE.search(instruction or ""):
        return None
    for text in (instruction or "", brief or ""):
        for pattern in _HEURISTICS:
            m = pattern.search(text)
            if not m:
                continue
            for sentence in _SENTENCE_RE.finditer(text):
                if sentence.start() <= m.start() < sentence.end():
                    return _clean(sentence.group(0), OBJECTIVE_TEXT_MAX) or None
            return _clean(m.group(0), OBJECTIVE_TEXT_MAX) or None
    return None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "yes"):
        return True
    if isinstance(value, str) and value.strip().lower() in ("false", "no"):
        return False
    return None


def _json_object(text: str) -> dict[str, Any] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def parse_decision(msg: dict[str, Any] | None) -> tuple[str, str] | None:
    """(mode, objective text) from the model's answer, or None when it gave nothing usable."""
    if not isinstance(msg, dict):
        return None
    data: dict[str, Any] | None = None
    for call in msg.get("tool_calls") or []:
        if call.get("name") != "decide_objective":
            continue
        raw = call.get("arguments")
        data = raw if isinstance(raw, dict) else _json_object(str(raw or ""))
        break
    if data is None:
        data = _json_object(str(msg.get("content") or ""))
    if data is None:
        return None
    driven = _as_bool(data.get("objective_driven"))
    if driven is None:
        return None
    text = _clean(data.get("objective"), OBJECTIVE_TEXT_MAX)
    if not driven:
        return FULL_ASSESSMENT, ""
    if not text:
        return None
    return OBJECTIVE, text


def flag_candidates(text: str) -> list[str]:
    """Strings in tool output or a report that look like a captured flag."""
    text = text or ""
    found: list[str] = []
    for m in _FLAG_RE.finditer(text):
        if m.group(0) not in found:
            found.append(m.group(0))
    if _FLAG_FILE_RE.search(text):
        for m in _HEX_FLAG_RE.finditer(text):
            if m.group(0) not in found:
                found.append(m.group(0))
    return found


def normalize_steps(raw: Any) -> list[str]:
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, list):
        return []
    steps = []
    for item in raw:
        line = _clean(item, STEP_MAX)
        line = re.sub(r"^(?:\d+[.)]|[-*])\s*", "", line)
        if line:
            steps.append(line)
    return steps


def result_message(objective: str, result: str, steps: list[str]) -> str:
    lead = "Result:\n\n" if "\n" in result else "Result: "
    lines = [f"{lead}{result}", "", f"Objective met: {objective}"]
    if steps:
        lines.append("How it was done:")
        lines += [f"{i}. {s}" for i, s in enumerate(steps[:STEPS_SHOWN], start=1)]
        if len(steps) > STEPS_SHOWN:
            lines.append(f"({len(steps) - STEPS_SHOWN} more steps in the activity log)")
    lines += ["", "The run has ended. Send a message or start a new run to keep testing more broadly."]
    return "\n".join(lines)


def unmet_message(objective: str, reason: str, plan: list[dict[str, Any]], candidates: list[str]) -> str:
    lines = [f"Objective not met: {objective}", f"Why the run ended: {reason}."]
    tried = [t for t in plan if t.get("title")]
    if tried:
        lines.append("What was tried:")
        for t in tried[:TRIED_SHOWN]:
            note = f", {t['note']}" if t.get("note") else ""
            lines.append(f"- {t['title']} ({t.get('status', 'pending')}{note})")
    else:
        lines.append("No task plan was written before the run ended.")
    if candidates:
        lines.append("Possible result seen but not confirmed: " + ", ".join(candidates[:3]))
    lines.append("Send a message to continue this run, or start a new run.")
    return "\n".join(lines)


def reminder_text(objective: str, candidates: list[str]) -> str:
    return (f"[REDCELL objective check] This run's objective: {objective}\n"
            f"Recent results contain what looks like a possible answer: {', '.join(candidates[:3])}. "
            "If it meets the objective, call objective_met now with the exact value and the steps that got "
            "there. Do not start new work first.")


def objective_directive(objective: str) -> str:
    return (
        "OBJECTIVE MODE. This run has one concrete objective: " + objective + "\n"
        "Work toward that result only. Do not run a full assessment of everything in scope; look at other areas "
        "only when they help reach the objective.\n"
        "After every executor report, check whether the objective is met. As soon as it is met and you have the "
        "evidence, record it as a finding or loot and call objective_met with the result (for a flag, the exact "
        "flag value) and the steps that got there. REDCELL then stops the executors, keeps the findings, posts "
        "your result to the operator and ends the run. Use objective_met, not finish, for a met objective.\n"
        "If the objective cannot be reached (the target is down, the leads are exhausted, or something blocks "
        "you), call finish with a summary of what you tried and what blocked you.")


def executor_directive(objective: str) -> str:
    return ("This run has one objective: " + objective + "\nStay on what your task needs for it. If you reach the "
            "result, report it at once with the exact value and how you got it, instead of testing further.")


def reopened_note(state: ObjectiveState) -> str:
    return (f"[REDCELL] This run's objective ({state.text}) was met earlier and reported: {state.result}. The "
            "operator reopened the run, so follow their latest message. The run is no longer limited to that "
            "objective. Call finish when the new work is done.")


class ObjectiveMixin:
    def _objective_state(self) -> ObjectiveState:
        state = getattr(self, "_objective", None)
        if state is None:
            state = self._objective = ObjectiveState()
        return state

    def _objective_active(self) -> bool:
        return self._objective_state().active and not getattr(self, "_objective_met", False)

    async def _save_objective(self) -> None:
        async with session_scope() as s:
            await runs_repo.merge_planner(s, self.run_id, {OBJECTIVE_KEY: self._objective_state().to_json()})

    async def _decide_objective(self) -> None:
        """Settle once per run whether it is objective driven, and keep the answer on the run."""
        stored = ObjectiveState.from_json(getattr(self, "_objective_stored", None))
        if stored is not None:
            self._objective = stored
            if stored.mode == OBJECTIVE and stored.met and stored.closed:
                self._objective_reopened = True
            elif stored.mode == OBJECTIVE and stored.met:
                self._objective_met = True
                await self._event("orchestrator", "steer", "finishing an objective run that was met before a restart")
                await self._deliver_objective_result()
            return
        notes = await self._objective_planning_notes()
        if not ((self.instruction or "").strip() or (self.brief or "").strip() or notes):
            return
        decided: tuple[str, str] | None = None
        try:
            with side_call():
                msg = await self._complete([
                    {"role": "system", "content": DECIDE_SYSTEM},
                    {"role": "user", "content": self._objective_question(notes)},
                ], [DECIDE_TOOL])
            decided = parse_decision(msg)
        except Exception as exc:
            _log.warning("objective decision failed for run %s: %s", self.run_id, str(exc)[:200])
        source = "model"
        if decided is None:
            source = "heuristic"
            text = heuristic_objective(self.instruction, self.brief)
            decided = (OBJECTIVE, text) if text else (FULL_ASSESSMENT, "")
        mode, text = decided
        self._objective = ObjectiveState(mode=mode, text=text, source=source)
        try:
            await self._save_objective()
        except Exception:
            _log.warning("could not store the objective for run %s", self.run_id, exc_info=True)
        if mode == OBJECTIVE:
            await self._event("orchestrator", "steer", f"objective mode: {text} (the run ends when it is met)")

    async def _objective_planning_notes(self) -> str | None:
        try:
            notes = await planning_notes(self.run_id)
        except Exception:
            return None
        return notes[-NOTES_MAX:] if notes else None

    def _objective_question(self, notes: str | None = None) -> str:
        parts = [f"Run name: {self.run_name or 'not set'}"]
        parts.append(f"Run instruction: {(self.instruction or '').strip() or 'none'}")
        parts.append(f"Engagement brief: {(self.brief or '').strip() or 'none'}")
        if notes:
            parts.append("Planning chat before the run (operator and planner, for context only):\n" + notes)
        return "\n".join(parts)

    def _objective_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self._objective_active():
            return [*tools, OBJECTIVE_MET_TOOL]
        return tools

    def _objective_preamble(self) -> str | None:
        if not self._objective_active():
            return None
        return objective_directive(self._objective_state().text)

    def _objective_executor_note(self) -> str | None:
        if not self._objective_active():
            return None
        return executor_directive(self._objective_state().text)

    def _objective_reopened_note(self) -> str | None:
        if not getattr(self, "_objective_reopened", False):
            return None
        self._objective_reopened = False
        return reopened_note(self._objective_state())

    def _objective_watch(self, text: str) -> None:
        if not self._objective_active():
            return
        seen = getattr(self, "_objective_seen", None)
        if seen is None:
            seen = self._objective_seen = []
        for candidate in flag_candidates(text):
            if candidate not in seen:
                seen.append(candidate)

    def _objective_reminder(self) -> str | None:
        if not self._objective_active():
            return None
        seen = list(getattr(self, "_objective_seen", None) or [])
        reminded = int(getattr(self, "_objective_reminded", 0) or 0)
        if len(seen) <= reminded or getattr(self, "_objective_reminders", 0) >= MAX_REMINDERS:
            return None
        self._objective_reminded = len(seen)
        self._objective_reminders = getattr(self, "_objective_reminders", 0) + 1
        return reminder_text(self._objective_state().text, seen[reminded:])

    async def _declare_objective_met(self, args: dict[str, Any]) -> dict[str, Any]:
        state = self._objective_state()
        if state.mode != OBJECTIVE:
            return {"error": "this run has no single objective to declare met; call finish when the work is done"}
        if not self._objective_active():
            return {"error": "the objective was already declared met; the run is ending"}
        result = clean_result(args.get("result"))
        steps = normalize_steps(args.get("steps"))
        if not result:
            return {"error": "result is required: give the result itself, for a flag the exact value"}
        if not steps:
            return {"error": "steps are required: list the steps that got to the result, one line each"}
        self._objective_met = True
        state.met, state.result, state.steps = True, result, steps
        await self._event("orchestrator", "steer", f"objective met: {_clean(result, 200)}")
        try:
            await self._save_objective()
        except Exception:
            _log.warning("could not store the met objective for run %s", self.run_id, exc_info=True)
        await self._deliver_objective_result()
        await self._wind_down_executors()
        await self._close_open_tasks("not needed, the objective was met")
        return {"ok": True, "note": "The objective is recorded and the operator has the result. The run is ending."}

    async def _deliver_objective_result(self) -> None:
        state = self._objective_state()
        if not state.met or state.delivered:
            return
        await self._message_operator(result_message(state.text, state.result, state.steps))
        state.delivered = True
        try:
            await self._save_objective()
        except Exception:
            _log.warning("could not store the delivered objective for run %s", self.run_id, exc_info=True)

    async def _close_objective(self) -> None:
        state = self._objective_state()
        if state.mode != OBJECTIVE or not state.met or state.closed:
            return
        state.closed = True
        try:
            await self._save_objective()
        except Exception:
            _log.warning("could not close the objective for run %s", self.run_id, exc_info=True)

    async def _wind_down_executors(self) -> None:
        for task in list(getattr(self, "_cmd_tasks", ()) or ()):
            if not task.done():
                task.cancel()
        self._wake_event().set()
        pending = {t for t in self._executor_tasks if not t.done()}
        if pending:
            await asyncio.wait(pending, timeout=WIND_DOWN_SECONDS)
        leftover = [t for t in pending if not t.done()]
        for task in leftover:
            task.cancel()
        if leftover:
            await asyncio.wait(leftover, timeout=5.0)
        self._drain_reports()

    async def _close_open_tasks(self, note: str) -> None:
        tasks = self._plan_state()
        if not any(t.get("status") in OPEN_STATUSES for t in tasks):
            return
        closed = [{**t, "status": "dropped", "note": note} if t.get("status") in OPEN_STATUSES
                  else t for t in tasks]
        try:
            await self._update_plan({"tasks": closed})
        except Exception:
            _log.warning("could not close the open plan tasks for run %s", self.run_id, exc_info=True)

    async def _objective_closing(self, reason: str | None) -> None:
        """When an objective run ends without the objective met and without a finish summary, say why."""
        if not reason or not self._objective_active():
            return
        candidates = list(getattr(self, "_objective_seen", None) or [])
        try:
            await self._message_operator(unmet_message(self._objective_state().text, reason, self._plan_state(),
                                                       candidates))
        except Exception:
            _log.warning("could not post the objective closing for run %s", self.run_id, exc_info=True)

