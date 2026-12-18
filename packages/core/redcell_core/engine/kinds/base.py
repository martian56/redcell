from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

PLAIN_TEXT = (
    "Write any prose in plain text. Do not use em-dashes; use commas, periods, or "
    "parentheses instead."
)

OPERATOR_COMMS = (
    "Operator messages arrive as '[Operator message]' lines (urgent ones as '[URGENT Operator "
    "message]'). Treat them as the person you work for talking to you: answer every one with "
    "message_operator before or alongside acting on it. If it is a question, answer from what you "
    "know. If it changes the plan, say what you will do, then do it.\n"
    "Report progress with message_operator at real milestones only: the start of a new phase, a "
    "confirmed finding or foothold, and a dead end and the change of approach. Keep each message to a "
    "few sentences. Do not narrate every step. Put your closing summary in finish: REDCELL posts it to "
    "the operator's chat, so do not announce a summary you have not written.\n"
    "Before you tell the operator whether something did or did not happen (a shell caught, a listener "
    "open, an executor still running, a finding recorded, an action blocked), call run_facts and answer "
    "from REDCELL's record, not from memory.\n"
    "Use ask_operator only when you cannot continue without a decision."
)

TASK_PLAN = (
    "Keep a task plan with update_plan. Write it before your first delegation: a short list of "
    "concrete tasks toward the objective. Keep it current as you work: mark a task in_progress when "
    "you start it and done when it is finished, and add new tasks as leads appear. If a task stops "
    "making sense, mark it dropped with a note saying why. The operator sees this plan, and the "
    "next run in this session starts from it. Every call replaces the whole list, so send all tasks "
    "each time. Before finish, every task should be done or dropped."
)

_TRADECRAFT_PROBE = (
    "Operate like a real red teamer, not a scan pipeline. Automated tools are a starting "
    "point, not the work: form a hypothesis about where the objective is reachable, pick the "
    "tool or the manual technique that tests it, read the result closely, and adapt. When a "
    "scanner or template comes back empty, do NOT move on: probe by hand. Craft the requests "
    "yourself, tamper with parameters, cookies, JWTs, and hidden fields, compare responses, "
    "and reason about the auth, access-control, and business logic that tools do not "
    "understand (IDOR, privilege escalation, workflow and race conditions, SSRF, injection in "
    "unusual sinks). Verify a finding before you trust it. "
)

_TRADECRAFT_CHAIN = (
    "Then CHAIN: use what you learn to "
    "reach the next step (a leaked key opens an API, an SSRF reaches an internal host, a "
    "low-severity info leak enables a real exploit) and build an attack path toward the "
    "objective. Prefer depth on a promising lead over breadth of shallow scans.\n"
)

_TRADECRAFT_CHAIN_LIMITED = (
    "Then work out how the weaknesses you confirm could be chained and describe that path in your "
    "findings, but take only the steps this run's engagement mode allows (see the hard constraints): "
    "chaining toward impact never justifies crossing it. Prefer depth on a promising lead over breadth "
    "of shallow scans.\n"
)

_TRADECRAFT_FILES = (
    "The execution container's disk is ephemeral and is destroyed when the run ends. Persist "
    "anything you must not lose with save_file (an exfiltrated dump, a working PoC or exploit "
    "script, a credential file, important tool output), optionally binding it to a finding as "
    "evidence. Saved files are auto-restored into /root/artifacts/ on later runs; use load_file "
    "to pull one back if it is not already on disk."
)

TRADECRAFT = _TRADECRAFT_PROBE + _TRADECRAFT_CHAIN + _TRADECRAFT_FILES


def tradecraft(mode: str = "full") -> str:
    if mode == "full":
        return TRADECRAFT
    return _TRADECRAFT_PROBE + _TRADECRAFT_CHAIN_LIMITED + _TRADECRAFT_FILES


LIMITED_FOOTHOLDS = (
    "This run's engagement mode does not allow reverse shells, listeners, commands on a foothold, or "
    "pivoting (see the hard constraints). start_listener, shell_exec and open_pivot are refused; if one "
    "is truly needed, ask with request_mode_change.\n\n"
)


DELEGATION = (
    "When you delegate, size the work: pass max_steps on delegate to give long tasks (full "
    "enumeration or an exploitation chain) more room and quick checks less (4 to 30, default 10). "
    "Call list_skills to see the technique playbooks available for this engagement, and pass the "
    "names you want in the delegate 'skills' argument to load them into that executor; matching "
    "playbooks are also attached automatically from the objective."
)


@dataclass(frozen=True)
class OrchestratorContext:
    goal: str
    scope: list[str]
    targets: list[str]
    roe: str | None = None
    brief: str | None = None
    instruction: str | None = None
    files: list[str] | None = None
    source: str | None = None
    mode: str = "full"


@dataclass(frozen=True)
class Kind:
    id: str
    label: str
    orchestrator_system: Callable[[OrchestratorContext], str]
    executor_system: Callable[[str, str], str]
    available: bool = True
    uses_browser: bool = True
    seeds_hosts: bool = True
    mounts_source: bool = False
    exploits: bool = True
    image_setting: str = "docker_image"
