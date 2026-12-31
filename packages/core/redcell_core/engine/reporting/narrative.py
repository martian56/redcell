"""Write the report prose with the engagement's LLM. Returns a structured dict;
all output is humanized (see text.py)."""

from __future__ import annotations

import json
import re
from typing import Any

from ...repositories.findings import severity_rank
from ..provider_errors import describe_provider_error
from ..usage import book_session_call
from .footholds import where_left
from .remediation import remediation_for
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
    '  "executive_summary": "2-4 short paragraphs for a non-technical executive: what was tested and the '
    'headline risk.",\n'
    '  "overview": "1-2 paragraphs on the engagement approach and what the team did.",\n'
    '  "methodology": "1 paragraph describing the methodology appropriate to the engagement kind '
    '(see the framework hint), not a generic pentest description.",\n'
    '  "posture": "1 short paragraph summarizing overall risk posture without repeating the executive summary.",\n'
    '  "recommendations": ["prioritized strategic recommendation", "..."],\n'
    '  "findings": {"<finding_id>": {"impact": "business/technical impact in 1-3 sentences", '
    '"remediation": "concrete remediation steps in 1-4 sentences"}}\n'
    "}\n"
    "Provide a findings entry for every finding id given. Keep each field tight. Never say that the targets were "
    "cleaned up or that access was removed: left_on_target lists what is still there, and a separate section shows it.\n\n"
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
    "- Keep 'accepted_risk' and 'dismissed' distinct from 'fixed'. An accepted risk is neither fixed nor "
    "unresolved: say it was accepted and do not list it as work to do. Use resolution_summary and "
    "counts_by_status so reported totals match the underlying data."
)


NO_MODEL = "no_model"
BAD_OUTPUT = "bad_output"
MODEL_ERROR = "model_error"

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
            f"{remediation_for(f)}"
        )
    if f.status == "fixed":
        return humanize("No further remediation required; finding is marked as fixed.")
    if f.status == "accepted_risk" and not f.remediation:
        return humanize("No remediation is planned because the risk was accepted.")
    return humanize(remediation_for(f))


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

_CONTRADICTORY_CLAIM = re.compile(
    r"\b(?:"
    r"(?:all|every)(?:\s+\d+)?\s+(?:recorded\s+)?(?:findings?|issues?|vulnerabilities|items?)\s+"
    r"(?:are|were|have\s+been)\s+(?:marked\s+as\s+)?(?:resolved|fixed|remediated|closed|addressed|patched)"
    r"|(?:everything|all\s+risks?)\s+(?:is|are|has\s+been|have\s+been)\s+"
    r"(?:resolved|fixed|remediated|closed|addressed|patched)"
    r"|no\s+(?:further|additional|outstanding|remaining|pending)\s+"
    r"(?:action|remediation|work|fixes?|steps?|attention)"
    r"|no\s+(?:action|remediation)\s+(?:is\s+)?(?:required|needed|necessary)"
    r"|no\s+(?:unresolved|open|remaining|active|outstanding|reproducible)\s+"
    r"(?:findings?|issues?|vulnerabilities|items?|risks?)"
    r"|no\s+(?:findings?|issues?|vulnerabilities|items?|risks?)\s+remain"
    r"|zero\s+(?:unresolved|open|remaining|reproducible)\s+"
    r"(?:findings?|issues?|vulnerabilities|items?|risks?)"
    r"|retest\s+(?:found|showed|confirmed|detected)\s+no\s+reproducible"
    r"|no\s+(?:retest\s+)?conflicts?"
    r"|not\s+reproduc\w*"
    r"|nothing\s+(?:left\s+)?to\s+(?:fix|remediate|address|resolve)"
    r"|remediation\s+(?:is|appears|looks)\s+complete"
    r"|all[- ]clear"
    r"|clean\s+bill\s+of\s+health"
    r"|(?:clean|all[- ]clear|strong|healthy|fully\s+(?:remediated|resolved|secure|patched))\s+"
    r"(?:security\s+)?posture"
    r"|(?:(?:overall|current|security|risk)\s+)?posture\s+(?:is|remains|looks|appears)\s+"
    r"(?:all[- ]clear|clean|strong|healthy|low[- ]risk|minimal|satisfactory|good|"
    r"fully\s+(?:remediated|resolved|secure|patched)|free\s+of\s+(?:issues?|vulnerabilities|risks?))"
    r"|(?:environment|application|system|engagement)\s+(?:is|looks|appears)\s+"
    r"(?:clean|fully\s+(?:remediated|resolved|secure|patched)|"
    r"free\s+of\s+(?:known\s+)?(?:issues?|vulnerabilities|risks?))"
    r")\b",
    re.I,
)


def _conflict_note(conflicts: list) -> str:
    if not conflicts:
        return ""
    noun = "finding" if len(conflicts) == 1 else "findings"
    return (
        f"{len(conflicts)} {noun} marked as fixed still reproduced on retest, "
        "a conflict requiring operator attention."
    )


def _posture_conflict_note(conflicts: list) -> str:
    if not conflicts:
        return ""
    noun = "finding" if len(conflicts) == 1 else "findings"
    return (
        f"Security posture is not clear because {len(conflicts)} {noun} marked as fixed "
        "still reproduced on retest, requiring operator attention."
    )


def _conflict_rec(conflicts: list) -> str:
    if not conflicts:
        return ""
    noun = "finding" if len(conflicts) == 1 else "findings"
    return (
        f"Review and resolve the {len(conflicts)} {noun} marked as fixed that still "
        "reproduced on retest; operator attention is required."
    )


def _mentions_retest_conflict(text: str, note: str) -> bool:
    return bool(note) and note.lower() in text.lower()


def _strip_contradictory_sentences(text: str, note: str) -> list[str]:
    paragraphs: list[str] = []
    for raw_para in re.split(r"\n\s*\n", text):
        kept: list[str] = []
        for sentence in _SENTENCE_SPLIT.split(raw_para.strip()):
            s = sentence.strip()
            if not s:
                continue
            if s != note and _CONTRADICTORY_CLAIM.search(s):
                continue
            kept.append(s)
        if kept:
            paragraphs.append(" ".join(kept))
    return paragraphs


def _ensure_conflict_disclosure(summary: Any, conflicts: list, *, note: str | None = None) -> str:
    exact = humanize(note if note is not None else _conflict_note(conflicts))
    text = summary.strip() if isinstance(summary, str) else ""
    if not text:
        return exact
    paragraphs = _strip_contradictory_sentences(text, exact)
    if not paragraphs:
        return exact
    joined = "\n\n".join(paragraphs)
    if _mentions_retest_conflict(joined, exact):
        return joined
    sep = " " if joined.endswith((".", "!", "?")) else ". "
    return f"{joined}{sep}{exact}"


def _enforce_conflict_recommendations(raw: Any, conflicts: list) -> list[str]:
    exact = humanize(_conflict_rec(conflicts))
    items = raw if isinstance(raw, list) else []
    kept: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        cleaned = _strip_contradictory_sentences(item, exact)
        if not cleaned:
            continue
        text = " ".join(cleaned)
        if text not in kept:
            kept.append(text)
    if not any(_mentions_retest_conflict(item, exact) for item in kept):
        kept.insert(0, exact)
    return kept


def _resolution_groups(findings) -> tuple[list, list, list, int, int]:
    fixed = [f for f in findings if f.status == "fixed" and not _still_reproduces(f)]
    conflicts = [f for f in findings if _is_retest_conflict(f)]
    unresolved = [f for f in findings if f.status not in ("dismissed", "accepted_risk")
                  and (f.status != "fixed" or _still_reproduces(f))]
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


_FALLBACK_OVERVIEW = {
    "network": "The team enumerated the in-scope targets, mapped the attack surface, and validated "
               "exploitable conditions. Findings below are recorded with evidence and remediation guidance.",
    "general": "The team examined the in-scope targets and recorded the issues it found. Findings below are "
               "recorded with evidence and remediation guidance.",
    "code": "The team reviewed the in-scope source code for security weaknesses. Findings below are recorded "
            "with evidence and remediation guidance.",
    "mobile": "The team reviewed the in-scope mobile application for security weaknesses. Findings below are "
              "recorded with evidence and remediation guidance.",
    "osint": "The team collected public information about the in-scope subject and recorded the exposure it "
             "found. Findings below are recorded with evidence and remediation guidance.",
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


def _count_sentence(findings, status_note: str = "") -> str:
    n = len(findings)
    if not n:
        return "The engagement recorded no findings."
    total = f"The engagement identified {n} {'finding' if n == 1 else 'findings'}{status_note}"
    *_, crit, high = _resolution_groups(findings)
    worst = [f"{c} unresolved {sev} severity {'issue' if c == 1 else 'issues'}"
             for c, sev in ((crit, "critical"), (high, "high")) if c]
    if worst:
        return f"{total}, including {' and '.join(worst)}."
    if any(f.severity in ("critical", "high") for f in findings):
        return f"{total}, including 0 unresolved critical or high severity issues."
    return f"{total}, none of them critical or high severity."


def _fallback(session, findings, *, reason: str, detail: str = "") -> dict:
    """Deterministic prose when the model is unavailable or returns unusable output."""
    fixed, conflicts, unresolved, crit, high = _resolution_groups(findings)
    accepted = sum(1 for f in findings if f.status == "accepted_risk")
    if fixed and not unresolved and not accepted:
        executive_summary = (
            f"This report covers the security assessment of {session.name} for {session.client}. "
            f"{'The one recorded finding is' if len(fixed) == 1 else f'All {len(fixed)} recorded findings are'} "
            "marked as fixed, with no unresolved issues remaining."
        )
        recommendations = [
            humanize("No outstanding remediation is required for the findings marked as fixed."),
            humanize("Keep regression checks in place to prevent these issues from returning."),
        ]
    else:
        status_parts = [f"{len(fixed)} fixed"] if fixed else []
        if accepted:
            status_parts.append(f"{accepted} accepted risk")
        status_note = f" ({', '.join([*status_parts, f'{len(unresolved)} unresolved'])})" if status_parts else ""
        retest_note = f" {_conflict_note(conflicts)}" if conflicts else ""
        priority_note = (
            " Remediation of the unresolved high and critical items should be prioritized."
            if (crit or high)
            else " Review the unresolved findings below." if unresolved
            else " Review the accepted risks below." if accepted
            else ""
        )
        executive_summary = (
            f"This report covers the security assessment of {session.name} for {session.client}. "
            f"{_count_sentence(findings, status_note)}{retest_note}{priority_note}"
        )
        recommendations = []
        if findings:
            recommendations.append(humanize(
                "Prioritize remediation of unresolved critical and high severity findings."
                if (crit or high)
                else "Address unresolved findings according to business risk." if unresolved or not accepted
                else "Review the accepted risks regularly to confirm they are still acceptable."
            ))
        if conflicts:
            recommendations.append(humanize(_conflict_rec(conflicts)))
        if findings and (unresolved or not accepted):
            recommendations.append(humanize("Re-test unresolved findings after fixes to confirm closure."))
    posture_text = humanize(
        "Overall posture reflects the severity and resolution status of the findings recorded in this report."
    )
    if conflicts:
        posture_text = f"{posture_text} {humanize(_posture_conflict_note(conflicts))}"
    return {
        "executive_summary": humanize(executive_summary),
        "overview": humanize(_FALLBACK_OVERVIEW.get(session.kind or "network", _FALLBACK_OVERVIEW["network"])),
        "methodology": humanize(_FALLBACK_METHOD.get(session.kind or "network", _FALLBACK_METHOD["network"])),
        "posture": posture_text,
        "recommendations": recommendations,
        "findings": {
            f.id: {
                "impact": humanize(f"See finding: {f.title}."),
                "remediation": _default_remediation(f),
            }
            for f in findings
        },
        "fallback": True,
        "fallback_reason": reason,
        "fallback_detail": detail,
    }


def _parse_narrative(content: str) -> dict | None:
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        text = text[start:end + 1]
    try:
        data = json.loads(text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    summary = data.get("executive_summary")
    if not isinstance(summary, str) or not summary.strip():
        return None
    raw_findings = data.get("findings")
    if raw_findings is None:
        normalized_findings: dict[str, dict[str, Any]] = {}
    elif isinstance(raw_findings, dict):
        normalized_findings = {
            str(k): v for k, v in raw_findings.items() if isinstance(v, dict)
        }
    elif isinstance(raw_findings, list):
        normalized_findings = {}
        for item in raw_findings:
            if not isinstance(item, dict):
                return None
            fid = item.get("id") or item.get("finding_id")
            if not isinstance(fid, str) or not fid:
                return None
            normalized_findings[fid] = {k: v for k, v in item.items() if k not in ("id", "finding_id")}
    else:
        return None
    data["findings"] = normalized_findings
    for key in ("fallback", "fallback_reason", "fallback_detail"):
        data.pop(key, None)
    recs = data.get("recommendations")
    if isinstance(recs, str):
        data["recommendations"] = [recs]
    elif recs is not None and not isinstance(recs, list):
        data.pop("recommendations", None)
    return data


async def write_narrative(llm, session, findings, hosts, loot, max_findings: int = 60,
                          operator_fields: dict[str, set[str]] | None = None, left_on_target=None) -> dict:
    data = await _write_narrative(llm, session, findings, hosts, loot, max_findings, left_on_target)
    for f in findings:
        if "remediation" in (operator_fields or {}).get(f.id, ()):
            data["findings"][f.id]["remediation"] = f.remediation or ""
    return data


async def _write_narrative(llm, session, findings, hosts, loot, max_findings: int, left_on_target) -> dict:
    if llm is None:
        return _fallback(session, findings, reason=NO_MODEL)
    subset = sorted(findings, key=lambda f: (-severity_rank(f.severity), -(f.cvss or 0)))[:max_findings]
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
            "accepted_risk": status_counts.get("accepted_risk", 0),
            "unresolved": len(unresolved),
            "unresolved_critical": crit,
            "unresolved_high": high,
            "fixed_with_reproducible_retest": len(conflicts),
            "fixed_with_reproducible_retest_ids": [f.id for f in conflicts],
        },
        "findings": [_finding_brief(f) for f in subset],
        "hosts": [{"host": h.host, "ip": h.ip, "tech": h.tech or []} for h in hosts[:40]],
        "loot": [{"kind": x.kind, "label": x.label, "source": x.source} for x in loot[:40]],
        "left_on_target": [{"type": a.kind, "where": where_left(a), "why": a.note} for a in (left_on_target or [])[:20]],
    }
    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": _KIND_HINT.get(session.kind or "network", _KIND_HINT["network"])},
        {"role": "user", "content": "Engagement data:\n" + json.dumps(payload, default=str)},
    ]
    data: dict | None = None
    for _ in range(2):
        try:
            out = await llm.complete(messages)
        except Exception as exc:
            info = describe_provider_error(exc, secrets=[getattr(llm.cfg, "api_key", None) or ""])
            return _fallback(session, findings, reason=MODEL_ERROR, detail=info.summary())
        await book_session_call(session.id, out, messages, (llm.cfg.provider, llm.cfg.model))
        data = _parse_narrative(out.get("content") or "")
        if data is not None:
            break
        messages = [
            *messages,
            {"role": "user", "content": (
                "Your previous reply was not valid JSON matching the schema. "
                "Return only a single JSON object with an executive_summary and findings keyed by finding id."
            )},
        ]
    if data is None:
        return _fallback(session, findings, reason=BAD_OUTPUT)

    def h(v: Any) -> Any:
        if isinstance(v, str):
            return humanize(v)
        if isinstance(v, list):
            return [h(x) for x in v]
        if isinstance(v, dict):
            return {k: h(x) for k, x in v.items()}
        return v

    data = h(data)
    standard = _fallback(session, findings, reason=BAD_OUTPUT)
    for section in ("overview", "methodology", "posture"):
        text = data.get(section)
        if not isinstance(text, str) or not text.strip():
            data[section] = standard[section]
    if conflicts:
        data["executive_summary"] = _ensure_conflict_disclosure(data.get("executive_summary"), conflicts)
        data["posture"] = _ensure_conflict_disclosure(
            data.get("posture"), conflicts, note=_posture_conflict_note(conflicts),
        )
        data["recommendations"] = _enforce_conflict_recommendations(data.get("recommendations"), conflicts)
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
