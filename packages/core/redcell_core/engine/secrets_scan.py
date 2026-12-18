"""Hard-coded secret detection for code reviews: build a grep sweep over the
source tree and parse the hits. No external binary is needed, so it runs in any
execution image. Recorded findings cite CWE-798 (Use of Hard-coded Credentials)."""

from __future__ import annotations

import re
import shlex

# (label, extended-regex). Specific patterns first so classification prefers them
# over the broad assigned-secret catch-all.
SECRET_PATTERNS: list[tuple[str, str]] = [
    ("AWS access key id", r"AKIA[0-9A-Z]{16}"),
    ("Private key block", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("GitHub token", r"gh[pousr]_[0-9A-Za-z]{30,}"),
    ("Slack token", r"xox[baprs]-[0-9A-Za-z-]{10,}"),
    ("Google API key", r"AIza[0-9A-Za-z_-]{35}"),
    ("Stripe secret key", r"sk_live_[0-9A-Za-z]{20,}"),
    ("JWT", r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("Assigned secret", r"(password|passwd|secret|api[_-]?key|access[_-]?token|token)['\"]?\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
]

_EXCLUDE_DIRS = ("node_modules", ".git", "dist", "build", "vendor", ".venv", "__pycache__")

_HIT_RE = re.compile(r"^(?P<file>.+?):(?P<line>\d+):(?P<text>.*)$")
_COMPILED = [(label, re.compile(pat, re.IGNORECASE)) for label, pat in SECRET_PATTERNS]


def build_grep_command(path: str = "/src", max_hits: int = 200) -> str:
    alternation = "|".join(f"({pat})" for _, pat in SECRET_PATTERNS)
    excludes = " ".join(f"--exclude-dir={shlex.quote(d)}" for d in _EXCLUDE_DIRS)
    safe_path = shlex.quote(path or "/src")
    return f"grep -rEniI {excludes} -e {shlex.quote(alternation)} {safe_path} 2>/dev/null | head -{int(max_hits)}"


def classify(text: str) -> str:
    for label, rx in _COMPILED:
        if rx.search(text):
            return label
    return "Possible secret"


def parse_grep_hits(output: str, max_hits: int = 100) -> list[dict]:
    """Parse `file:line:text` grep output into deduped secret hits. The matched
    text is kept only as a short snippet for the operator; callers must not store
    the secret value in finding titles."""
    seen: set[tuple[str, int]] = set()
    hits: list[dict] = []
    for raw in output.splitlines():
        m = _HIT_RE.match(raw.strip())
        if not m:
            continue
        key = (m["file"], int(m["line"]))
        if key in seen:
            continue
        seen.add(key)
        hits.append({
            "file": m["file"],
            "line": int(m["line"]),
            "kind": classify(m["text"]),
            "snippet": m["text"].strip()[:160],
        })
        if len(hits) >= max_hits:
            break
    return hits
