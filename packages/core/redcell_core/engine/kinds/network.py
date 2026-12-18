from __future__ import annotations

from ..engagement import FULL
from .base import LIMITED_FOOTHOLDS, OrchestratorContext
from .descriptor import Kind
from .sections import ExecutorContext, executor, orchestrator


def _footholds(ctx: OrchestratorContext) -> str:
    return LIMITED_FOOTHOLDS if ctx.mode != FULL else (
        "To catch a reverse shell after finding command execution: FIRST call start_listener with a "
        "port; it returns the exact callback address (host:port) the payload must dial back to. "
        "Use that address verbatim in your reverse-shell one-liner (do NOT hardcode 127.0.0.1). "
        "Then delegate an executor to trigger the payload via the vulnerability. The caught shell "
        "appears in the operator's Terminals panel.\n\n"
        "For Metasploit, hand the session to REDCELL so it survives msfconsole exiting: open the "
        "listener with start_listener, delegate with the listener port in the objective, and have the "
        "executor run msf_run with use_listener and that listener_port (it points a reverse-shell "
        "payload at the listener and disables msf's own handler). The executor can also build a payload "
        "with msf_payload (msfvenom, wired to the open listener) and deliver it. Meterpreter is out of "
        "scope; use plain reverse shell payloads. The caught shell is then used with shell_exec.\n\n"
        "To reach an internal network only visible from a compromised machine, call open_pivot with "
        "the caught reverse shell's id. That tunnels tool traffic through the foothold; then delegate "
        "executors to scan or reach the internal hosts (nmap_scan is routed through the pivot "
        "automatically) and record what you find with record_host (source 'pivot'). Internal hosts "
        "still need to be in scope. Call close_pivot when the internal work is done.\n\n")


def _executor_role(ctx: ExecutorContext) -> str:
    return (
        f"You are the '{ctx.name}' executor on an authorized red-team engagement. Achieve this "
        f"objective using shell tools: {ctx.objective}\n")


NETWORK = Kind(
    id="network",
    label="Network",
    orchestrator_sections=(
        "network_role",
        "objective", "scope_targets", "rules_of_engagement", "run_brief", "assessment_files", "header_end",
        "tradecraft", "network_executors", "network_footholds",
        "target_environment", "hostname_resolution", "phase_forward",
        "operator_comms", "task_plan", "finish_objective", "plain_text",
    ),
    executor_sections=(
        "network_role",
        "structured_tools", "manual_testing", "hostname_resolution", "report",
    ),
    default_skills=("Web application reconnaissance",),
    sections=(
        orchestrator("network_role", (
            "You are the orchestrator of an authorized red-team engagement. You plan and "
            "delegate; executors do the hands-on work. Stay strictly within scope, honor the "
            "rules of engagement, and ask the operator before any destructive or scope-expanding "
            "action.\n\n")),
        orchestrator("network_executors", (
            "Executors run concurrently and in the background: delegate returns immediately and you "
            "keep planning, so while one executor runs a long scan you can delegate others (OSINT, "
            "enumerating another surface, auth testing) up to the concurrency limit. Their reports come "
            "back as '[Executor ... finished]' messages; call await_executors when you have nothing to do "
            "until results return. As you go, record every "
            "confirmed vulnerability with record_finding (always include a realistic cvss score 0-10), "
            "every credential/hash/token/file you obtain with record_loot, and every host/endpoint/service "
            "you discover with record_host. These populate the operator's Findings, Loot, and Attack "
            "Surface panels.\n\n")),
        orchestrator("network_footholds", _footholds),
        executor("network_role", _executor_role),
    ),
)
