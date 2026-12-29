"""Write the report prose with the engagement's LLM. Returns a structured dict;
all output is humanized (see text.py)."""

from __future__ import annotations

import json
from typing import Any

from ..usage import book_session_call
from .text import humanize

_SYSTEM = (
    "You are a senior penetration tester writing the narrative for a professional, client-facing "
    "engagement report. Write in clear, direct, humanized professional English.\n\n"
    "HARD STYLE RULES (a human editor will reject the report otherwise):\n"
    "- Never use em-dashes or en-dashes. Use commas, periods, or parentheses.\n"
    "- Never use smart/curly quotes; use straight quotes.\n"
    "- Do not use AI-tell phrases: no 'delve', 'it is important to note', 'in today's ever-evolving', "
    "'furthermore', 'moreover', 'leverage' as filler, 'robust', 'seamless', 'navigate the complexities', "
    "'testament to', 'unlock', 'realm', 'landscape'.\n"
    "- Active voice, concrete, concise. No marketing fluff. Reference findings by their real titles and "
    "affected locations. Write the way an experienced consultant writes for a technical client.\n\n"
    "Return ONLY valid JSON, no markdown fences, matching exactly this schema:\n"
    "{\n"
    '  "executive_summary": "2-4 short paragraphs for a non-technical executive: what was tested, the '
    'headline risk, and the overall security posture.",\n'
    '  "overview": "1-2 paragraphs on the engagement approach and what the team did.",\n'
    '  "methodology": "1 paragraph describing the methodology appropriate to the engagement kind '
    '(see the framework hint), not a generic pentest description.",\n'
    '  "posture": "1 short paragraph summarizing overall risk posture.",\n'
    '  "recommendations": ["prioritized strategic recommendation", "..."],\n'
    '  "findings": {"<finding_id>": {"impact": "business/technical impact in 1-3 sentences", '
    '"remediation": "concrete remediation steps in 1-4 sentences"}}\n'
    "}\n"
    "Provide a findings entry for every finding id given. Keep each field tight."
)


_KIND_HINT = {
    "network": "Engagement kind: network/host penetration test. Frame methodology around PTES and OWASP "
               "WSTG (recon, mapping, exploitation, post-exploitation, pivoting).",
    "general": "Engagement kind: general security assessment. Adapt the methodology to what was actually "
               "tested; do not force a network-pentest framing.",
    "code": "Engagement kind: source code security review (SAST). Frame methodology around code review "
            "and OWASP ASVS (data flow, input handling, auth, crypto, dependencies). Do not describe "
            "network exploitation or post-exploitation.",
    "mobile": "Engagement kind: mobile application security assessment. Frame methodology around OWASP "
              "MASVS/MASTG (package and permission review, static analysis, and dynamic instrumentation "
              "if a device was used). Do not describe network pentest phases.",
    "osint": "Engagement kind: OSINT intelligence gathering. Frame methodology around passive collection "
             "and public-source analysis (entities, profiles, sources, and exposure). Do not describe "
             "exploitation or post-exploitation. Emphasize the subject's public footprint and exposures.",
}


def _finding_brief(f) -> dict:
    tail = ((f.evidence_response or f.evidence_request or "") or "")[:400]
    return {
        "id": f.id, "title": f.title, "severity": f.severity, "cvss": f.cvss,
        "cvss_vector": getattr(f, "cvss_vector", None), "cwe": f.cwe, "location": f.location, "status": f.status,
        "description": (getattr(f, "description", None) or "")[:800],
        "existing_remediation": (f.remediation or "")[:400], "evidence": tail,
    }


_FALLBACK_METHOD = {
    "network": "Testing followed a standard methodology covering reconnaissance, surface mapping, "
               "exploitation, and post-exploitation, aligned with PTES and the OWASP Web Security "
               "Testing Guide.",
    "general": "The assessment covered reconnaissance, surface mapping, and validation of the issues "
               "recorded below.",
    "code": "The review followed a source code security methodology (data-flow and control-flow review "
            "of authentication, input handling, and cryptography), aligned with OWASP ASVS.",
    "mobile": "The assessment followed a mobile application security methodology (package and permission "
              "review, static analysis, and dynamic instrumentation where a device was available), "
              "aligned with the OWASP MASVS and MASTG.",
    "osint": "Collection followed a passive OSINT methodology using public sources only, building a "
             "picture of the subject's entities, profiles, and public exposure.",
}


def _fallback(session, findings) -> dict:
    """Deterministic prose when no LLM key is configured."""
    n = len(findings)
    fixed = [f for f in findings if f.status == "fixed"]
    unresolved = [f for f in findings if f.status not in ("fixed", "dismissed")]
    crit = sum(1 for f in unresolved if f.severity == "critical")
    high = sum(1 for f in unresolved if f.severity == "high")
    if n > 0 and not unresolved and fixed:
        executive_summary = (
            f"This report covers the security assessment of {session.name} for {session.client}. "
            f"All {len(fixed)} recorded findings are marked as fixed, with no unresolved issues remaining."
        )
        recommendations = [
            humanize("No outstanding remediation is required for the findings marked as fixed."),
            humanize("Keep regression checks in place to prevent these issues from returning."),
        ]
    else:
        status_note = f" ({len(fixed)} fixed, {len(unresolved)} unresolved)" if fixed else ""
        priority_note = (
            "Remediation of the unresolved high and critical items should be prioritized."
            if (crit or high)
            else "Review the unresolved findings below."
        )
        executive_summary = (
            f"This report covers the security assessment of {session.name} for {session.client}. "
            f"The engagement identified {n} findings{status_note}, including {crit} unresolved critical "
            f"and {high} unresolved high severity issues. {priority_note}"
        )
        recommendations = [
            humanize(
                "Prioritize remediation of unresolved critical and high severity findings."
                if (crit or high)
                else "Address unresolved findings according to business risk."
            ),
            humanize("Re-test unresolved findings after fixes to confirm closure."),
        ]
    return {
        "executive_summary": humanize(executive_summary),
        "overview": humanize(
            "The team enumerated the in-scope targets, mapped the attack surface, and validated "
            "exploitable conditions. Findings below are recorded with evidence and remediation guidance."),
        "methodology": humanize(_FALLBACK_METHOD.get(session.kind or "network", _FALLBACK_METHOD["network"])),
        "posture": humanize(
            "Overall posture reflects the severity and resolution status of the findings recorded in this report."),
        "recommendations": recommendations,
        "findings": {
            f.id: {
                "impact": humanize(f"See finding: {f.title}."),
                "remediation": humanize(
                    "No further remediation required; finding is marked as fixed."
                    if f.status == "fixed"
                    else (f.remediation or "Apply standard remediation for this issue class.")
                ),
            }
            for f in findings
        },
    }


async def write_narrative(llm, session, findings, hosts, loot, max_findings: int = 60) -> dict:
    if llm is None:
        return _fallback(session, findings)
    subset = findings[:max_findings]
    status_counts: dict[str, int] = {}
    for f in findings:
        status_counts[f.status] = status_counts.get(f.status, 0) + 1
    payload = {
        "session": {"name": session.name, "client": session.client,
                    "scope": session.scope or [], "targets": session.targets or [],
                    "roe": session.roe or "", "kind": session.kind},
        "counts": {sev: sum(1 for f in findings if f.severity == sev)
                   for sev in ("critical", "high", "medium", "low", "info")},
        "counts_by_status": status_counts,
        "findings": [_finding_brief(f) for f in subset],
        "hosts": [{"host": h.host, "ip": h.ip, "tech": h.tech or []} for h in hosts[:40]],
        "loot": [{"kind": x.kind, "label": x.label, "source": x.source} for x in loot[:40]],
    }
    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": _KIND_HINT.get(session.kind or "network", _KIND_HINT["network"])},
        {"role": "user", "content": "Engagement data:\n" + json.dumps(payload, default=str)},
    ]
    try:
        out = await llm.complete(messages)
    except Exception:
        return _fallback(session, findings)
    await book_session_call(session.id, out, messages, (llm.cfg.provider, llm.cfg.model))
    try:
        content = (out.get("content") or "").strip()
        if content.startswith("```"):
            content = content.strip("`")
            content = content[content.find("{"):content.rfind("}") + 1]
        data = json.loads(content)
    except Exception:
        return _fallback(session, findings)

    def h(v: Any) -> Any:
        if isinstance(v, str):
            return humanize(v)
        if isinstance(v, list):
            return [h(x) for x in v]
        if isinstance(v, dict):
            return {k: h(x) for k, x in v.items()}
        return v

    data = h(data)
    # Guarantee every finding has an entry.
    data.setdefault("findings", {})
    for f in findings:
        data["findings"].setdefault(f.id, {
            "impact": humanize(f"Impact relates to: {f.title}."),
            "remediation": humanize(f.remediation or "Apply standard remediation for this issue class."),
        })
    return data
