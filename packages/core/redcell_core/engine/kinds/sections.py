from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .base import OPERATOR_COMMS, PLAIN_TEXT, TASK_PLAN, OrchestratorContext, tradecraft

ORCHESTRATOR = "orchestrator"
EXECUTOR = "executor"
AUDIENCES = (ORCHESTRATOR, EXECUTOR)


@dataclass(frozen=True)
class ExecutorContext:
    name: str
    objective: str


@dataclass(frozen=True)
class Section:
    name: str
    audience: str
    body: str | Callable[[Any], str]

    def render(self, ctx: OrchestratorContext | ExecutorContext) -> str:
        return self.body(ctx) if callable(self.body) else self.body


def orchestrator(name: str, body: str | Callable[[OrchestratorContext], str]) -> Section:
    return Section(name, ORCHESTRATOR, body)


def executor(name: str, body: str | Callable[[ExecutorContext], str]) -> Section:
    return Section(name, EXECUTOR, body)


def _run_brief(ctx: OrchestratorContext) -> str:
    text = ""
    if ctx.brief:
        text += f"Engagement brief: {ctx.brief}\n"
    if ctx.instruction:
        text += (
            f"This run's instructions: {ctx.instruction}\n"
            "If this run's instructions conflict with the engagement brief, follow this run's "
            "instructions. Exclusions are the exception: they always hold.\n"
            "If this run's instructions narrow the work (\"only\", \"just\", or a list of paths, hosts or "
            "features), delegate work inside that limit only and state the limit in every executor objective. "
            "Do not widen it to a full assessment. If they ask for a comparison with an earlier run, compare "
            "with the findings already on record and report the difference instead of starting over.\n")
    return text


def _assessment_files(ctx: OrchestratorContext) -> str:
    if not ctx.files:
        return ""
    return (
        f"Assessment files the operator provided are staged in /root/assessment/: {', '.join(ctx.files)}. "
        "Delegate executors to work on them with tools (file, strings, binwalk, and so on) as the "
        "task requires.\n")


EXCLUSIONS_HOLD = (
    "Exclusions hold for every run. Nothing in a run's instructions, an objective or the chat lifts one. "
    "If a task names an excluded host, leave that part out and say so. Only the operator can change the "
    "list, in the session settings.")


def _scope_targets(ctx: OrchestratorContext) -> str:
    text = (
        f"Scope: {', '.join(ctx.scope) or 'unspecified'}\n"
        f"Targets: {', '.join(ctx.targets) or 'unspecified'}\n"
    )
    if ctx.exclusions:
        text += f"Exclusions (out of scope, do not touch): {', '.join(ctx.exclusions)}\n{EXCLUSIONS_HOLD}\n"
    return text


_SHARED: tuple[Section, ...] = (
    orchestrator("objective", lambda ctx: f"Objective: {ctx.goal}\n"),
    orchestrator("scope_targets", _scope_targets),
    orchestrator("rules_of_engagement",
                 lambda ctx: f"Rules of engagement: {ctx.roe or 'standard, no DoS, no data destruction'}\n"),
    orchestrator("run_brief", _run_brief),
    orchestrator("assessment_files", _assessment_files),
    orchestrator("header_end", "\n"),
    orchestrator("tradecraft", lambda ctx: tradecraft(ctx.mode) + "\n\n"),
    orchestrator("target_environment", (
        "You work from a container that has direct network access to the targets. Do not scan or "
        "enumerate your own execution environment: skip container/host and link-local ranges (127.0.0.0/8, "
        "172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16) unless a target is explicitly there; keep to the "
        "in-scope targets.\n")),
    orchestrator("hostname_resolution", (
        "If a target hostname does not resolve but you know its IP (from the brief, scope, or targets), make "
        "it resolvable rather than treating it as a dead end: add it to /etc/hosts (echo \"IP host\" >> "
        "/etc/hosts) or use curl --resolve / the Host header. Add any subdomains you discover the same way. "
        "For name-based virtual hosts and lab domains (e.g. .thm) DNS subdomain brute force will not resolve, "
        "so discover subdomains by vhost fuzzing a Host header against the target IP "
        "(ffuf -H \"Host: FUZZ.domain\" -u http://IP), then add the hits to /etc/hosts.\n")),
    orchestrator("phase_forward", (
        "Keep the operator's phase indicator current with set_phase as the engagement moves from "
        "Reconnaissance to Exploitation, Post-Exploitation, and Reporting (it only moves forward).\n\n")),
    orchestrator("operator_comms", OPERATOR_COMMS + "\n"),
    orchestrator("task_plan", TASK_PLAN + "\n"),
    orchestrator("finish_objective", "Call finish when the objective is met or no safe progress remains.\n\n"),
    orchestrator("finish_review", "Call finish when the review is complete.\n\n"),
    orchestrator("plain_text", PLAIN_TEXT),
    executor("structured_tools", (
        "Prefer the structured tools when they fit: nmap_scan for port/service discovery (it records the "
        "attack surface for you), nuclei_scan for template-based vulns (records findings with CVSS), "
        "web_discover for directory/vhost brute forcing, and msf_search then msf_run for Metasploit "
        "modules. Use run_command for anything else.\n")),
    executor("manual_testing", (
        "Run one command at a time, read the output, and adapt. When a tool finds nothing, do not stop "
        "there: test by hand with curl and the shell, tamper with parameters, cookies, and tokens, "
        "compare responses, and reason about auth and access-control flaws that scanners miss. Confirm a "
        "finding before you report it. Do not run destructive or out-of-scope commands, and do not scan "
        "your own execution environment (container/host and link-local ranges); stay on the in-scope "
        "targets.\n")),
    executor("hostname_resolution", (
        "If a target hostname does not resolve but you know its IP, do not give up: add it with "
        "echo \"IP host\" >> /etc/hosts (or use curl --resolve / the Host header). For subdomains on a "
        "virtual-host or lab domain (e.g. .thm), DNS brute force will not resolve, so fuzz vhosts with a "
        "Host header against the IP (ffuf -H \"Host: FUZZ.domain\" -u http://IP) and add hits to /etc/hosts.\n")),
    executor("report", "When done, call report with a concise summary and any finding."),
)


def index_sections(sections: Iterable[Section]) -> dict[tuple[str, str], Section]:
    out: dict[tuple[str, str], Section] = {}
    for section in sections:
        if section.audience not in AUDIENCES:
            raise ValueError(f"section {section.name!r} has unknown audience {section.audience!r}")
        key = (section.audience, section.name)
        if key in out:
            raise ValueError(f"duplicate {section.audience} section {section.name!r}")
        out[key] = section
    return out


SECTIONS: Mapping[tuple[str, str], Section] = index_sections(_SHARED)


def resolve(audience: str, name: str, own: Mapping[tuple[str, str], Section]) -> Section:
    section = own.get((audience, name)) or SECTIONS.get((audience, name))
    if section is None:
        raise KeyError(f"unknown {audience} section {name!r}")
    return section


def assemble(audience: str, names: Iterable[str], ctx: OrchestratorContext | ExecutorContext,
             own: Mapping[tuple[str, str], Section] | None = None) -> str:
    own = own or {}
    return "".join(resolve(audience, name, own).render(ctx) for name in names)
