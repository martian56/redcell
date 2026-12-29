"""Write the report prose with the engagement's LLM. Returns a structured dict;
all output is humanized (see text.py)."""

from __future__ import annotations

import json
import re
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
    "Provide a findings entry for every finding id given. Keep each field tight.\n\n"
    "STATUS AND RETEST RULES:\n"
    "- status is the operator's finding decision; retest_status is the latest automated retest result. "
    "They are separate facts. Never change or misstate the operator's reported status.\n"
    "- A finding with status 'fixed' and retest_status 'reproducible' (also marked with "
    "retest_conflict: true and listed in resolution_summary.fixed_with_reproducible_retest_ids) "
    "is a conflict requiring operator attention. Count it as unresolved, describe the conflict plainly, "
    "and keep concrete remediation guidance for it.\n"
    "- Never claim that all issues are resolved or fixed when any finding has status 'fixed' and "
    "retest_status 'reproducible'.\n"
    "- A finding with status 'fixed' and no reproducible retest result is resolved; do not recommend "
    "new remediation for it.\n"
    "- Keep 'accepted_risk' and 'dismissed' distinct from 'fixed'. Use resolution_summary and "
    "counts_by_status so reported totals match the underlying data."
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


def _still_reproduces(f) -> bool:
    return getattr(f, "retest_status", None) == "reproducible"


def _is_retest_conflict(f) -> bool:
    return f.status == "fixed" and _still_reproduces(f)


def _default_remediation(f) -> str:
    if _is_retest_conflict(f):
        return humanize(
            "Marked as fixed, but a later retest still reproduced this issue "
            "(conflict requiring operator attention). "
            f"{f.remediation or 'Apply standard remediation for this issue class.'}"
        )
    if f.status == "fixed":
        return humanize("No further remediation required; finding is marked as fixed.")
    return humanize(f.remediation or "Apply standard remediation for this issue class.")


def _conflict_note(conflicts: list) -> str:
    if not conflicts:
        return ""
    noun = "finding" if len(conflicts) == 1 else "findings"
    return (
        f"{len(conflicts)} {noun} marked as fixed still reproduced on retest, "
        "a conflict requiring operator attention."
    )


def _mentions_retest_conflict(text: str) -> bool:
    low = text.lower()
    if re.search(r"\bno\s+(?:retest\s+)?conflicts?\b", low) or re.search(r"\bnot\s+reproduc", low):
        return False
    return (
        "retest" in low
        and "reproduc" in low
        and ("conflict" in low or "operator attention" in low or "operator review" in low)
    )


def _ensure_conflict_disclosure(summary: Any, conflicts: list) -> str:
    note = humanize(_conflict_note(conflicts))
    text = summary.strip() if isinstance(summary, str) else ""
    if not text:
        return note
    if _mentions_retest_conflict(text):
        return text
    sep = " " if text.endswith((".", "!", "?")) else ". "
    return f"{text}{sep}{note}"


def _resolution_groups(findings) -> tuple[list, list, list, int, int]:
    fixed = [f for f in findings if f.status == "fixed" and not _still_reproduces(f)]
    conflicts = [f for f in findings if _is_retest_conflict(f)]
    unresolved = [f for f in findings if f.status != "dismissed" and (f.status != "fixed" or _still_reproduces(f))]
    crit = sum(1 for f in unresolved if f.severity == "critical")
    high = sum(1 for f in unresolved if f.severity == "high")
    return fixed, conflicts, unresolved, crit, high


def _finding_brief(f) -> dict:
    tail = ((f.evidence_response or f.evidence_request or "") or "")[:400]
    brief = {
        "id": f.id, "title": f.title, "severity": f.severity, "cvss": f.cvss,
        "cvss_vector": getattr(f, "cvss_vector", None), "cwe": f.cwe, "location": f.location, "status": f.status,
        "retest_status": getattr(f, "retest_status", None),
        "description": (getattr(f, "description", None) or "")[:800],
        "existing_remediation": (f.remediation or "")[:400], "evidence": tail,
    }
    if _is_retest_conflict(f):
        brief["retest_conflict"] = True
    return brief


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
    fixed, conflicts, unresolved, crit, high = _resolution_groups(findings)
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
        retest_note = f" {_conflict_note(conflicts)}" if conflicts else ""
        priority_note = (
            "Remediation of the unresolved high and critical items should be prioritized."
            if (crit or high)
            else "Review the unresolved findings below."
        )
        executive_summary = (
            f"This report covers the security assessment of {session.name} for {session.client}. "
            f"The engagement identified {n} findings{status_note}, including {crit} unresolved critical "
            f"and {high} unresolved high severity issues.{retest_note} {priority_note}"
        )
        recommendations = [
            humanize(
                "Prioritize remediation of unresolved critical and high severity findings."
                if (crit or high)
                else "Address unresolved findings according to business risk."
            ),
        ]
        if conflicts:
            recommendations.append(
                humanize("Review and resolve conflicts where findings marked as fixed still reproduced on retest.")
            )
        recommendations.append(humanize("Re-test unresolved findings after fixes to confirm closure."))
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
                "remediation": _default_remediation(f),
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
    fixed, conflicts, unresolved, crit, high = _resolution_groups(findings)
    payload = {
        "session": {"name": session.name, "client": session.client,
                    "scope": session.scope or [], "targets": session.targets or [],
                    "roe": session.roe or "", "kind": session.kind},
        "counts": {sev: sum(1 for f in findings if f.severity == sev)
                   for sev in ("critical", "high", "medium", "low", "info")},
        "counts_by_status": status_counts,
        "resolution_summary": {
            "fixed": len(fixed),
            "unresolved": len(unresolved),
            "unresolved_critical": crit,
            "unresolved_high": high,
            "fixed_with_reproducible_retest": len(conflicts),
            "fixed_with_reproducible_retest_ids": [f.id for f in conflicts],
        },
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
    if not isinstance(data, dict):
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
    if conflicts:
        data["executive_summary"] = _ensure_conflict_disclosure(data.get("executive_summary"), conflicts)
    # Guarantee every finding has an entry.
    data.setdefault("findings", {})
    for f in findings:
        entry = data["findings"].get(f.id)
        if not isinstance(entry, dict):
            entry = {}
            data["findings"][f.id] = entry
        imp = entry.get("impact")
        if not isinstance(imp, str) or not imp.strip():
            entry["impact"] = humanize(f"Impact relates to: {f.title}.")
        rem = entry.get("remediation")
        if _is_retest_conflict(f) or not isinstance(rem, str) or not rem.strip():
            entry["remediation"] = _default_remediation(f)
    return data
