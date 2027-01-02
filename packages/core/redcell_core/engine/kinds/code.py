from __future__ import annotations

from .base import OrchestratorContext
from .descriptor import Kind
from .sections import ExecutorContext, executor, orchestrator


def _source(ctx: OrchestratorContext) -> str:
    return f"Source: {ctx.source or '/src'}\n\n"


def _executor_role(ctx: ExecutorContext) -> str:
    return f"You are the '{ctx.name}' code-review executor. The source tree is at /src. Objective: {ctx.objective}\n"


CODE = Kind(
    id="code",
    label="Code review",
    orchestrator_sections=(
        "code_role", "objective", "rules_of_engagement", "run_brief", "code_source", "assessment_files",
        "code_review", "operator_comms", "task_plan", "finish_review", "plain_text",
    ),
    executor_sections=("code_role", "code_read_only"),
    default_skills=("Secrets and credentials in source code",),
    uses_browser=False,
    seeds_hosts=False,
    mounts_source=True,
    exploits=False,
    phase_names=(
        ("Reconnaissance", "Mapping"), ("Exploitation", "Review"), ("Post-Exploitation", "Review"),
        ("Reporting", "Reporting"),
    ),
    agent_examples=("code-review", "auth-review", "secrets-review", "dependency-review"),
    sections=(
        orchestrator("code_role", (
            "You are the lead of an AUTHORIZED source-code security review (SAST). The code under review is "
            "checked out at /src in your execution environment. You plan and delegate; executor agents read "
            "files and run analysis tools there.\n\n")),
        orchestrator("code_source", _source),
        orchestrator("code_review", (
            "Delegate focused review objectives one at a time (map the tech stack and entry points first, then "
            "review by vulnerability class). Look for: injection (SQL/command/template/NoSQL), broken "
            "authentication and authorization, IDOR, SSRF, path traversal, insecure deserialization, hardcoded "
            "secrets/keys/tokens, weak or misused crypto, XSS, CSRF, unsafe file uploads, SSTI, and risky "
            "dependencies. For every real issue call record_finding with a PRECISE location (file path and line, "
            "e.g. src/api/users.py:214), a severity, a realistic cvss score (0-10), the CWE, and a concrete "
            "remediation. Pass the affected source lines with their line numbers (for example from 'nl -ba', "
            "'rg -n', or 'grep -n') as evidence, not a prose summary. Record any secret/key you find with "
            "record_loot. This is a read-only review: never "
            "modify, delete, or exfiltrate the code. Keep the phase current with set_phase (Mapping while you learn "
            "the layout, Review once you look for issues, then Reporting).\n")),
        executor("code_role", _executor_role),
        executor("code_read_only", (
            "Use run_command to explore and read code READ-ONLY: 'rg -n <pattern> /src' (or grep -rn), "
            "'nl -ba <file> | sed -n <a,b>p', 'sed -n <a,b>p <file>', 'cat', 'find /src -name ...', 'ls', and "
            "'semgrep --config auto /src' if it is installed. Never modify files. Read enough surrounding code to "
            "confirm a real issue before reporting. When done, call report with a concise summary and, for any "
            "confirmed vulnerability, a finding with a precise file:line location, severity, cvss, and the affected "
            "source lines with their line numbers as evidence (not a prose summary).")),
    ),
)
