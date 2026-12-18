"""Map findings to SARIF 2.1.0 for CI and security tooling."""

from __future__ import annotations

import hashlib
import re

from ...cwe import normalize_cwe_id, validate_cwe

_LEVEL = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note"}

_CODE_LOCATION = re.compile(r"^(?P<path>.+?):(?P<line>\d+)(?::(?P<col>\d+))?$")
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_SOURCE_EXT = {
    "py", "js", "jsx", "ts", "tsx", "mjs", "cjs", "java", "kt", "kts", "scala", "go", "rb", "php",
    "c", "h", "cc", "cpp", "cxx", "hpp", "cs", "rs", "swift", "m", "mm", "dart", "lua", "pl", "sh",
    "bash", "ps1", "sql", "html", "htm", "vue", "svelte", "xml", "json", "yml", "yaml", "toml", "ini",
    "cfg", "conf", "tf", "gradle", "properties", "ex", "exs", "erl", "hs", "clj", "smali", "plist",
    "env", "dockerfile", "jsp", "aspx", "cshtml", "twig", "erb",
}


def rule_id_for(f) -> str:
    """Stable rule id: the normalized CWE when present, else a hash of the title."""
    cwe = normalize_cwe_id(f.cwe)
    if cwe:
        return cwe
    title = re.sub(r"\s+", " ", (f.title or "").strip().lower())
    return "RC-" + hashlib.sha1(title.encode()).hexdigest()[:10]


def code_region(location: str | None) -> tuple[str, int, int | None] | None:
    """Split a code location like src/app.py:42 or src/app.py:42:7 into path, line, column."""
    loc = (location or "").strip()
    if not loc or "://" in loc or any(c.isspace() for c in loc):
        return None
    m = _CODE_LOCATION.match(loc)
    if not m:
        return None
    path = m.group("path")
    if ":" in (path[2:] if _DRIVE.match(path) else path):
        return None
    name = re.split(r"[\\/]", path)[-1]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else name.lower()
    if not ("/" in path or "\\" in path or ext in _SOURCE_EXT):
        return None
    line = int(m.group("line"))
    if line < 1:
        return None
    col = int(m.group("col")) if m.group("col") else None
    return path.replace("\\", "/"), line, (col if col and col >= 1 else None)


def _physical_location(location: str | None) -> dict:
    region = code_region(location)
    if region is None:
        return {"artifactLocation": {"uri": location or "unspecified"}}
    path, line, col = region
    out = {"startLine": line}
    if col is not None:
        out["startColumn"] = col
    return {"artifactLocation": {"uri": path}, "region": out}


def build_sarif(findings) -> dict:
    rules: dict[str, dict] = {}
    results = []
    for f in findings:
        rule_id = rule_id_for(f)
        vector = getattr(f, "cvss_vector", None) or None
        references = list(getattr(f, "references", None) or [])
        if rule_id not in rules:
            cwe_name = validate_cwe(f.cwe).name if rule_id.startswith("CWE-") else None
            rules[rule_id] = {
                "id": rule_id,
                "name": (cwe_name or f.title or rule_id)[:120],
                "shortDescription": {"text": cwe_name or f.title},
                "defaultConfiguration": {"level": _LEVEL.get(f.severity, "warning")},
                "properties": {"security-severity": str(f.cvss or 0.0), "cwe": normalize_cwe_id(f.cwe) or ""},
            }
            if cwe_name:
                rules[rule_id]["helpUri"] = f"https://cwe.mitre.org/data/definitions/{rule_id[4:]}.html"
        rule = rules[rule_id]
        if (f.cvss or 0.0) > float(rule["properties"]["security-severity"]):
            rule["properties"]["security-severity"] = str(f.cvss)
        if references:
            rule.setdefault("helpUri", references[0])
            known = rule["properties"].setdefault("references", [])
            for ref in references:
                if ref not in known and len(known) < 10:
                    known.append(ref)
        props = {"severity": f.severity, "cvss": f.cvss, "status": f.status,
                 "cwe": f.cwe or "", "findingId": f.id}
        if vector:
            props["cvssVector"] = vector
        if references:
            props["references"] = references
        results.append({
            "ruleId": rule_id,
            "level": _LEVEL.get(f.severity, "warning"),
            "message": {"text": f"{f.title} ({f.severity}, CVSS {f.cvss})"},
            "locations": [{"physicalLocation": _physical_location(f.location)}],
            "properties": props,
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "REDCELL",
                "informationUri": "https://redcell.local",
                "rules": list(rules.values()),
            }},
            "results": results,
        }],
    }
