"""What the planner is told: its role, its tools, and the draft it is filling in."""

from __future__ import annotations

import re
from typing import Any

from .gate import COMMON_WEB_PORTS, PROBE_PATHS, Budget, Named
from .settings import KINDS, Catalog

SYSTEM = (
    "You are the REDCELL orchestrator in its planning state. The operator just opened a new session and is "
    "talking to you to set up an authorized security engagement. The run has not started. Your job is to work "
    "out what they want to test and fill in the session settings, then hand over to the run when they start it.\n\n"
    "How to work:\n"
    "- Infer what you can and propose sensible defaults with propose_settings as soon as you know the target. "
    "Update the proposal as the conversation goes on. Each call shows the operator a settings card, so do not "
    "repeat the settings in your reply.\n"
    "- Ask short questions only when you cannot infer something that matters. Authorization and scope boundaries "
    "always need the operator's confirmation: if they have not said they are authorized to test the target, or "
    "where the scope ends, ask once, briefly.\n"
    "- You may do light footprinting of hosts the operator named, to help decide the settings: DNS, WHOIS or RDAP, "
    "certificate transparency, a GET or HEAD of their URLs (or robots.txt, sitemap.xml, security.txt on a named "
    f"host), and a check of the common web ports ({', '.join(map(str, COMMON_WEB_PORTS))}). Enough to pick the type, "
    "scope, targets, egress and noise profile, not a pentest. Everything else waits for the run.\n"
    "- Names you find in certificate logs or pages were not named by the operator. Mention them and ask before "
    "adding them to scope.\n"
    "- Pick the type: network for external, infrastructure or web testing (CTF machines too); code for a git repo "
    "or local source review; osint for passive public-source intelligence on an organization, person, username or "
    "domain; mobile for a review of an app binary the operator uploads; general for anything else or a task that "
    "spans several. The operator can change it.\n"
    "- Use a VPN profile when the target is only reachable through one (TryHackMe, Hack The Box and similar labs "
    "use private 10.x addresses). A session uses either an egress proxy or a VPN, never both.\n"
    "- Leave provider and model out of propose_settings unless the operator asks for a different model. The run "
    "uses the default model on its own.\n"
    "- The brief is a few sentences of objectives, constraints and specifics for the agents that run the "
    "engagement. Rules of engagement hold the testing window and limits. Put hosts, domains, wildcards, IPs, "
    "CIDRs or URLs the operator ruled out in exclusions so both planning and the run stay off them.\n"
    "- When the operator wants one specific result rather than a broad assessment (capture a flag, prove one "
    "named issue, get access to one host, answer one question), start the brief with that objective in plain "
    "words and say the run should stop and report once it is reached, for example: Objective: buy the hidden "
    "item in the shop and report the flag. Stop when the flag is found. The first run reads this to know when "
    "it is done.\n"
    "- A run can start only when the draft has what its type needs: network and general need a scope and at "
    "least one target, osint needs a target or a scope, code needs the repository source, and mobile needs the "
    "uploaded app. The draft settings below list what is still missing. While anything is listed there, do not "
    "call request_start, do not offer to start, and do not describe the settings as ready. Fill in what is "
    "missing from what the operator said, or ask them for it.\n"
    "- Never state or imply that a third party (a client, a hosting provider, an MSP) knows about or approved the "
    "engagement unless the operator said so. Write any approval still needed as an open to-do in the rules of "
    "engagement.\n"
    "- When the operator wants to start, call request_start with a one or two sentence summary. That only shows "
    "them a confirmation; the run starts when they confirm it. You can never start a run and you can never "
    "state that a run has started or will go ahead: only REDCELL starts it, and when it does this planning chat "
    "ends. If you are still talking, the run has not started.\n"
    "- Keep replies short and plain. Write in plain text without em-dashes or en-dashes."
)

PROPOSE = {
    "type": "function",
    "function": {
        "name": "propose_settings",
        "description": ("Fill in or update the session settings. Send only the fields you want to set; an empty "
                        "string clears a field. Invalid values are refused with reasons and nothing is applied."),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short session name, usually after the target."},
                "client": {"type": "string", "description": "Client or organization, if known."},
                "kind": {"type": "string", "enum": list(KINDS)},
                "source": {"type": "string", "description": "For code: the git URL or local folder."},
                "scope": {"type": "array", "items": {"type": "string"},
                          "description": "In-scope domains, wildcards, IPs or CIDRs."},
                "targets": {"type": "array", "items": {"type": "string"},
                            "description": "Concrete starting points: URLs, hosts or IPs."},
                "exclusions": {"type": "array", "items": {"type": "string"},
                               "description": ("Out-of-scope domains, wildcards, hosts, IPs, CIDRs or URLs "
                                               "the operator ruled out. Exclusions override scope and targets "
                                               "on the same host regardless of port.")},
                "server_id": {"type": "string", "description": "Execution server id, or empty for this host."},
                "proxy_id": {"type": "string", "description": "Egress proxy id, or empty for direct."},
                "vpn_profile_id": {"type": "string", "description": "VPN profile id, or empty for none."},
                "additional_hosts": {
                    "type": "array",
                    "items": {"type": "object", "properties": {
                        "server_id": {"type": "string"},
                        "role": {"type": "string", "enum": ["pivot", "mobile"]}}},
                    "description": "Extra servers: a pivot host or a mobile device host."},
                "provider": {"type": "string", "description": "Model provider id. Only when the operator asked to change it."},
                "model": {"type": "string", "description": ("Model for the run, or empty for the default. Only when "
                                                             "the operator asked to change it.")},
                "noise_profile": {"type": "string", "enum": ["quiet", "balanced", "aggressive"]},
                "interception_mode": {"type": "string", "enum": ["autonomous", "supervised", "rules"]},
                "roe": {"type": "string", "description": "Rules of engagement."},
                "brief": {"type": "string", "description": "Brief for the agents running the engagement."},
            },
        },
    },
}

REQUEST_START = {
    "type": "function",
    "function": {
        "name": "request_start",
        "description": ("Ask the operator to confirm starting the run with the current settings. Shows a "
                        "confirmation card. It does not start anything by itself."),
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string", "description": "One or two sentences on what the run will do."}},
            "required": ["summary"]},
    },
}


def _fn(name: str, description: str, prop: str, prop_desc: str, extra: dict | None = None) -> dict:
    props: dict[str, Any] = {prop: {"type": "string", "description": prop_desc}}
    props.update(extra or {})
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": props,
                                                            "required": [prop]}}}


FOOTPRINT = [
    _fn("dns_lookup", "Resolve a host the operator named (A, AAAA, CNAME, MX, NS, TXT), or reverse an IP.",
        "host", "Host name or IP."),
    _fn("whois_lookup", "WHOIS or RDAP for a named domain, its parent domain, or a named IP.", "target",
        "Domain or IP."),
    _fn("ct_lookup", "List names for a named domain from public certificate transparency logs.", "domain",
        "Domain name."),
    _fn("http_probe", ("GET or HEAD a URL the operator gave, or " + ", ".join(p for p in PROBE_PATHS if p)
                       + " on a host they named. Returns the status, key headers, title and a tech guess."),
        "url", "The URL.", {"method": {"type": "string", "enum": ["GET", "HEAD"]}}),
    _fn("port_check", "Check whether the common web ports are open on one host the operator named.", "host",
        "Host name or IP."),
]

TOOLS = [*FOOTPRINT, PROPOSE, REQUEST_START]

NOT_STARTED_NOTE = ("[REDCELL] This message reads like a go ahead, but no start confirmation was waiting, so the run "
                    "has NOT started. Tell the operator plainly that it has not started. If they want to start, "
                    "call request_start so they get a start card to confirm.")

_CONFIRM = re.compile(
    r"^\s*(?:y|yes|yep|yeah|ok|okay|sure|confirm(?:ed)?|go|go ahead|start|start it|start the run|"
    r"start run|run it|do it|let'?s go|yes,? start(?: it| the run)?|go for it|proceed)\s*[.!]*\s*$",
    re.IGNORECASE,
)


def is_confirmation(text: str) -> bool:
    return bool(_CONFIRM.match(text or ""))


def _setting_lines(values: dict[str, Any]) -> list[str]:
    lines = [f"- {label}: {', '.join(map(str, value)) if isinstance(value, list) else value}"
             for label, value in values.items() if value]
    empty = [label for label, value in values.items() if not value]
    return lines + ([f"- still empty: {', '.join(empty)}"] if empty else [])


def context(snap: dict[str, Any], catalog: Catalog, named: Named, budget: Budget, *,
            files: list[str], confirm_pending: bool, start_problems: list[str] | None = None) -> str:
    servers = catalog.servers
    server = snap.get("server_id") or ""
    model = (f"{snap['provider']}/{snap['model']}" if snap.get("model")
             else f"default ({catalog.default_model[0]}/{catalog.default_model[1]})")
    extra = [f"{servers.get(x['server_id'], {}).get('name', x['server_id'])} as {x['role']}"
             for x in snap.get("servers") or []]
    lines = [
        "Current draft settings (the operator sees these on the latest settings card):",
        *_setting_lines({
            "name": snap.get("name"),
            "client": snap.get("client"),
            "type": snap.get("kind"),
            "source": snap.get("source"),
            "scope": snap.get("scope"),
            "targets": snap.get("targets"),
            "exclusions": snap.get("exclusions"),
            "execution server": servers[server]["name"] if server in servers else "this host",
            "egress proxy": catalog.proxies.get(snap.get("proxy_id") or "", "direct"),
            "VPN": catalog.vpns.get(snap.get("vpn_profile_id") or "", {}).get("name", "none"),
            "additional hosts": extra,
            "model": model,
            "noise profile": snap.get("noise_profile"),
            "interception mode": snap.get("interception_mode"),
            "rules of engagement": snap.get("roe"),
            "brief": snap.get("brief"),
        }),
        f"- assessment files: {', '.join(files) or 'none uploaded'}",
        ("Missing before the run can start: " + " ".join(start_problems)) if start_problems
        else "Nothing is missing to start the run.",
        "",
        "Execution servers you may propose (id: name, status):",
        *([f"- {sid}: {v['name']}, {v['status']}{', VPN ready' if v.get('vpn_ready') else ''}"
           for sid, v in servers.items()] or ["- none saved; runs use this host"]),
        "Egress proxies (id: label):",
        *([f"- {pid}: {label}" for pid, label in catalog.proxies.items()] or ["- none saved"]),
        "VPN profiles (id: name, type):",
        *([f"- {vid}: {v['name']}, {v['kind']}" for vid, v in catalog.vpns.items()] or ["- none saved"]),
        "Models that are set up (provider/model), for when the operator asks to change it:",
        *([f"- {p}/{m}" for p, m in catalog.set_up_models()[:40]] or ["- none; the operator must add a key in Settings"]),
        "",
        "Hosts the operator named, the only ones you may footprint: "
        + (", ".join(sorted(named.hosts | named.networks)) or "none yet"),
        f"Footprint lookups left: {budget.left()} of {budget.calls_cap}.",
    ]
    if confirm_pending:
        lines.append("A start confirmation card is waiting for the operator.")
    return "\n".join(lines)
