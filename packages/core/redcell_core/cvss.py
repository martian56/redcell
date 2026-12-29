"""CVSS v3 base scores and the qualitative severity bands that go with them."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SEVERITIES = ("info", "low", "medium", "high", "critical")
DEFAULT_SCORE = {"critical": 9.5, "high": 8.0, "medium": 5.5, "low": 3.1, "info": 0.0}

_AV = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}
_AC = {"L": 0.77, "H": 0.44}
_PR_UNCHANGED = {"N": 0.85, "L": 0.62, "H": 0.27}
_PR_CHANGED = {"N": 0.85, "L": 0.68, "H": 0.5}
_UI = {"N": 0.85, "R": 0.62}
_CIA = {"H": 0.56, "L": 0.22, "N": 0.0}
_BASE = ("AV", "AC", "PR", "UI", "S", "C", "I", "A")
_OPTIONAL_METRICS: dict[str, tuple[str, ...]] = {
    "E": ("X", "U", "P", "F", "H"),
    "RL": ("X", "O", "T", "W", "U"),
    "RC": ("X", "U", "R", "C"),
    "CR": ("X", "L", "M", "H"),
    "IR": ("X", "L", "M", "H"),
    "AR": ("X", "L", "M", "H"),
    "MAV": ("X", "N", "A", "L", "P"),
    "MAC": ("X", "L", "H"),
    "MPR": ("X", "N", "L", "H"),
    "MUI": ("X", "N", "R"),
    "MS": ("X", "U", "C"),
    "MC": ("X", "N", "L", "H"),
    "MI": ("X", "N", "L", "H"),
    "MA": ("X", "N", "L", "H"),
}
_VERSIONS = ("CVSS:3.0", "CVSS:3.1")


def band(score: float) -> str:
    if score >= 9.0:
        return "critical"
    if score >= 7.0:
        return "high"
    if score >= 4.0:
        return "medium"
    if score > 0.0:
        return "low"
    return "info"


def _roundup(value: float) -> float:
    whole = round(value * 100000)
    if whole % 10000 == 0:
        return whole / 100000.0
    return (math.floor(whole / 10000) + 1) / 10.0


def parse_vector(vector: str | None) -> dict[str, str] | None:
    text = (vector or "").strip().upper()
    if not text:
        return None
    parts = text.split("/")
    if parts[0] not in _VERSIONS:
        return None
    metrics: dict[str, str] = {}
    for part in parts[1:]:
        key, sep, val = part.partition(":")
        if not sep or key in metrics:
            return None
        metrics[key] = val
    if any(k not in metrics for k in _BASE):
        return None
    if (metrics["AV"] not in _AV or metrics["AC"] not in _AC or metrics["PR"] not in _PR_UNCHANGED
            or metrics["UI"] not in _UI or metrics["S"] not in ("U", "C")
            or any(metrics[k] not in _CIA for k in ("C", "I", "A"))):
        return None
    return metrics


def base_score(vector: str | None) -> float | None:
    m = parse_vector(vector)
    if m is None:
        return None
    changed = m["S"] == "C"
    iss = 1 - (1 - _CIA[m["C"]]) * (1 - _CIA[m["I"]]) * (1 - _CIA[m["A"]])
    if changed:
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
    else:
        impact = 6.42 * iss
    pr = (_PR_CHANGED if changed else _PR_UNCHANGED)[m["PR"]]
    exploitability = 8.22 * _AV[m["AV"]] * _AC[m["AC"]] * pr * _UI[m["UI"]]
    if impact <= 0:
        return 0.0
    if changed:
        return _roundup(min(1.08 * (impact + exploitability), 10.0))
    return _roundup(min(impact + exploitability, 10.0))


def _number(raw: Any) -> float | None:
    try:
        value = float(raw) if raw is not None and raw != "" else None
    except (TypeError, ValueError):
        return None
    if value is None or math.isnan(value):
        return None
    return value


def _clamp(value: float) -> float:
    return round(max(0.0, min(10.0, value)), 1)


def validate_severity(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"invalid severity: {raw}")
    value = raw.strip().lower()
    if value not in SEVERITIES:
        raise ValueError(f"invalid severity: {raw}")
    return value


def validate_cvss(raw: Any) -> float:
    if isinstance(raw, bool) or raw is None:
        raise ValueError("cvss must be a number between 0.0 and 10.0")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("cvss must be a number between 0.0 and 10.0") from exc
    if not math.isfinite(value):
        raise ValueError("cvss must be a finite number between 0.0 and 10.0")
    if value < 0.0 or value > 10.0:
        raise ValueError("cvss must be between 0.0 and 10.0")
    return round(value, 1)


def normalize_vector(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError("cvss_vector must be a valid CVSS v3.0 or v3.1 vector")
    text = raw.strip().upper()
    if not text:
        return None
    metrics = parse_vector(text)
    if metrics is None:
        raise ValueError(f"invalid cvss_vector: {raw}")
    for key, val in metrics.items():
        if key in _BASE:
            continue
        allowed = _OPTIONAL_METRICS.get(key)
        if allowed is None:
            raise ValueError(f"invalid cvss_vector: unknown metric {key}")
        if val not in allowed:
            raise ValueError(f"invalid cvss_vector: invalid value {val} for {key}")
    return text


def _severity(raw: Any) -> str:
    value = str(raw or "").strip().lower()
    if value == "none":
        return "info"
    return value if value in SEVERITIES else "info"


@dataclass
class Rating:
    severity: str
    cvss: float
    vector: str | None
    notes: list[str]
    measured: bool = True


def rate(severity: Any, cvss: Any = None, vector: Any = None) -> Rating:
    label = _severity(severity)
    raw = _number(cvss)
    given = _clamp(raw) if raw is not None else None
    vec = (str(vector).strip() or None) if vector else None
    notes: list[str] = []
    computed = base_score(vec)
    if computed is not None:
        score = computed
        if raw is not None and raw > 0 and raw != computed:
            notes.append(f"cvss changed from {raw:g} to {computed}, the base score of the vector {vec}")
    elif given is not None and given > 0:
        score = given
        if raw != given:
            notes.append(f"cvss changed from {raw:g} to {given}, scores run from 0.0 to 10.0 with one decimal")
    else:
        return Rating(label, DEFAULT_SCORE[label], vec, notes, measured=False)
    derived = band(score)
    if derived != label:
        notes.append(f"severity changed from {label} to {derived} to match CVSS {score} "
                     f"(CVSS v3 bands: 0.1-3.9 low, 4.0-6.9 medium, 7.0-8.9 high, 9.0-10 critical)")
    return Rating(derived, score, vec, notes)


def _higher(a: str, b: str) -> str:
    return a if SEVERITIES.index(a) > SEVERITIES.index(b) else b


def merge(stored_severity: Any, stored_cvss: Any, stored_vector: Any, incoming: Rating) -> Rating:
    severity = _severity(stored_severity)
    score = _clamp(_number(stored_cvss) or 0.0)
    vector = (str(stored_vector).strip() or None) if stored_vector else None
    if not incoming.measured:
        if score > 0:
            label = _higher(severity, band(score))
            notes = [] if label == incoming.severity else [
                f"kept CVSS {score} and severity {label}; the stored score decides the severity, so send a cvss "
                "score or vector to change it"]
            return Rating(label, score, vector, notes)
        label = _higher(severity, incoming.severity)
        if label != incoming.severity:
            return Rating(label, score, vector, [])
        return Rating(label, incoming.cvss, incoming.vector or vector, [])
    if incoming.cvss > score:
        return incoming
    if incoming.cvss == score:
        label = _higher(severity, incoming.severity)
        return Rating(label, score, incoming.vector or vector, incoming.notes)
    note = (f"kept the stored rating {severity} {score}, which is higher than this report's "
            f"{incoming.severity} {incoming.cvss}")
    return Rating(severity, score, vector, [note])
