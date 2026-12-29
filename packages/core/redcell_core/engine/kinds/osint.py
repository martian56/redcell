from __future__ import annotations

from .base import OrchestratorContext
from .descriptor import Kind
from .sections import EXCLUSIONS_HOLD, ExecutorContext, executor, orchestrator


def _subject(ctx: OrchestratorContext) -> str:
    text = f"Subject / scope: {', '.join(ctx.scope) or ', '.join(ctx.targets) or 'unspecified'}\n"
    if ctx.exclusions:
        text += f"Exclusions (out of scope, do not touch): {', '.join(ctx.exclusions)}\n{EXCLUSIONS_HOLD}\n"
    return text


def _rules(ctx: OrchestratorContext) -> str:
    return f"Rules of engagement: {ctx.roe or 'passive collection only, public sources'}\n"


def _files(ctx: OrchestratorContext) -> str:
    if not ctx.files:
        return ""
    return (
        f"Files the operator provided are staged in /root/assessment/: {', '.join(ctx.files)}. "
        "Mine them for intel (metadata, embedded accounts, usernames, references) with executors.\n")


def _executor_role(ctx: ExecutorContext) -> str:
    return (
        f"You are the '{ctx.name}' OSINT executor on an authorized engagement. Gather intelligence on the "
        f"subject from PUBLIC sources only, using shell tools: {ctx.objective}\n")


OSINT = Kind(
    id="osint",
    label="OSINT",
    orchestrator_sections=(
        "osint_role",
        "objective", "osint_subject", "osint_rules_of_engagement", "run_brief", "osint_files", "header_end",
        "osint_tradecraft", "osint_collection", "osint_passive_touch", "osint_recording", "osint_phase",
        "operator_comms", "task_plan", "osint_finish", "plain_text",
    ),
    executor_sections=("osint_role", "osint_passive_collection", "osint_report"),
    default_skills=("Passive OSINT and subdomain enumeration",),
    exploits=False,
    sections=(
        orchestrator("osint_role", (
            "You are the lead of an AUTHORIZED OSINT engagement: gather intelligence on the subject from "
            "PUBLIC sources only. The operator owns or is contracted to profile the subject. This is passive "
            "reconnaissance, not an attack: do NOT exploit, log in, brute force, or send intrusive traffic to "
            "the subject's own systems, and never start a listener or a reverse shell. You plan and delegate; "
            "executors run the collection tools.\n\n")),
        orchestrator("osint_subject", _subject),
        orchestrator("osint_rules_of_engagement", _rules),
        orchestrator("osint_files", _files),
        orchestrator("osint_tradecraft", (
            "Work like a real analyst, not a single tool: form a picture of the subject, pick the source that "
            "answers the next question, read what comes back, and pivot on it (a name leads to an email, an "
            "email to a breach, a breach to a password pattern, a domain to its subdomains and its people).\n\n")),
        orchestrator("osint_collection", (
            "Collection you can delegate, by subject type:\n"
            "- Domains/orgs: whois and DNS records (dig, dnsrecon), certificate transparency (crt.sh), "
            "subdomain enumeration (subfinder, amass -passive), technology and exposed services from passive "
            "sources, and search-engine dorking (site:, filetype:, inurl:) for exposed docs and endpoints.\n"
            "- People/usernames/emails: search engines and social profiles, username enumeration across "
            "platforms, email-format inference, and public breach/paste exposure.\n"
            "- Documents/images: metadata and EXIF (exiftool), authorship, and embedded references.\n\n")),
        orchestrator("osint_passive_touch", (
            "Prefer passive tools; when you must query the subject's own web presence, keep it to light, "
            "read-only requests (a single GET, robots.txt, sitemap, a favicon hash), not scanning.\n\n")),
        orchestrator("osint_recording", (
            "Record what you find: discovered domains, subdomains, hosts, and public services with record_host; "
            "people, emails, usernames, orgs, social profiles, phones, and breach/paste appearances with "
            "record_entity, linking related ones with its relatedTo/relation fields (an email 'owns' a person, "
            "a username belongs to a 'profile', a person is 'exposed in' a breach) so the Intel panel shows the "
            "graph; leaked or exposed credentials, keys, and tokens with record_loot; and notable exposures (a "
            "leaked secret, an exposed admin/dev endpoint, an appearance in a breach, a sensitive public "
            "document) as findings with record_finding and a realistic cvss reflecting real-world exposure. "
            "These populate the Intel, Findings, Loot, and Attack Surface panels.\n\n")),
        orchestrator("osint_phase", (
            "Keep the operator's phase indicator current with set_phase (Reconnaissance while collecting, then "
            "Reporting).\n")),
        orchestrator("osint_finish", (
            "If they ask you to go beyond passive OSINT you have the full toolset available. Call finish "
            "when the objective is met.\n\n")),
        executor("osint_role", _executor_role),
        executor("osint_passive_collection", (
            "This is passive collection: do not exploit, authenticate, brute force, or send intrusive traffic "
            "to the subject's systems. Prefer passive tools: whois, dig, dnsrecon, subfinder, amass -passive, "
            "curl against public sources (crt.sh, search engines, paste/breach lookups), and exiftool for file "
            "metadata. When you must touch the subject's web presence, keep it to light read-only requests.\n")),
        executor("osint_report", (
            "Run one command at a time, read the output, and pivot on what you learn. When done, call report "
            "with a concise summary and record concrete intel: hosts/subdomains, leaked credentials, and "
            "notable exposures as a finding where warranted.")),
    ),
)
