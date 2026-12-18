"""CWE citation validation (issue #304).

Normalizes and validates CWE IDs against the official MITRE catalog.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib.resources import files


@dataclass(frozen=True)
class CweVerdict:
    """Result of validating a CWE citation."""

    valid: bool | None  # True, False, or None (absent)
    normalized: str | None
    name: str | None
    status: str | None
    reason: str | None


def normalize_cwe_id(raw: object) -> str | None:
    """Normalize a CWE citation to canonical 'CWE-<n>' form.

    Args:
        raw: The raw CWE citation. Usually text and accepted case-insensitively
             with surrounding whitespace, the repeated "CWE-CWE-89" prefix the
             nuclei scanner emits, and a bare number ("89"); non-string values
             are coerced with str() so a model emitting 89 still normalizes.

    Returns:
        Canonical "CWE-<n>" or None if the text cannot be parsed.
    """
    if raw is None:
        return None
    try:
        text = str(raw).strip()
    except Exception:
        return None
    if not text:
        return None

    # Handle CWE-CWE-<n> prefix (nuclei scanner emits this)
    text = re.sub(r"^CWE-CWE-", "CWE-", text, flags=re.IGNORECASE)

    # Try to match CWE-<n> or just <n>
    match = re.match(r"^CWE-(\d+)(?:$|\s*[:(,]|\s)", text, flags=re.IGNORECASE)
    if match:
        return f"CWE-{match.group(1)}"

    # Try bare number
    match = re.match(r"^(\d+)$", text)
    if match:
        return f"CWE-{match.group(1)}"

    return None


_catalog: dict[str, dict] | None = None


def load_catalog() -> dict[str, dict]:
    """Load the CWE catalog, cached per process.

    Returns:
        Dict mapping "CWE-<n>" -> {"name": ..., "status": ...}.
    """
    global _catalog
    if _catalog is None:
        catalog_file = files("redcell_core.data").joinpath("cwe_catalog.json")
        with open(catalog_file) as f:
            _catalog = json.load(f)
    return _catalog


def validate_cwe(raw: object) -> CweVerdict:
    """Validate a CWE citation against the official catalog.

    Args:
        raw: The raw CWE citation text.

    Returns:
        A CweVerdict with:
        - valid: True if parses, exists in catalog, and is not deprecated
        - valid: False if parses but unknown or deprecated
        - valid: None if no citation at all
        - normalized: The canonical "CWE-<n>" form if parseable
        - name: The weakness name if found in catalog
        - status: The weakness status (Draft, Incomplete, Deprecated, Stable)
        - reason: Explanation if invalid or absent
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return CweVerdict(valid=None, normalized=None, name=None, status=None, reason="No CWE citation provided")

    normalized = normalize_cwe_id(raw)
    if normalized is None:
        return CweVerdict(
            valid=False, normalized=None, name=None, status=None, reason=f"Could not parse as CWE reference: {raw!r}"
        )

    catalog = load_catalog()
    entry = catalog.get(normalized)

    if entry is None:
        return CweVerdict(
            valid=False,
            normalized=normalized,
            name=None,
            status=None,
            reason=f"CWE ID {normalized} not found in catalog",
        )

    if entry["status"] == "Deprecated":
        return CweVerdict(
            valid=False,
            normalized=normalized,
            name=entry["name"],
            status=entry["status"],
            reason=f"CWE ID {normalized} is deprecated",
        )

    return CweVerdict(valid=True, normalized=normalized, name=entry["name"], status=entry["status"], reason=None)
