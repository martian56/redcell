"""Structured OSINT tool wrappers: build the command and parse the output into
records, so a passive lookup feeds the attack surface the way the active scanners
do. Pure and unit-testable; the runner runs the command and records the results."""

from __future__ import annotations

import re
import shlex

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+"
    r"(?:[a-z]{2,63}|xn--[a-z0-9](?:[a-z0-9-]{0,57}[a-z0-9])?)$",
    re.IGNORECASE,
)


def build_subfinder_command(domain: str) -> str:
    return "subfinder -silent -d " + shlex.quote(domain)


def parse_subdomains(output: str, root: str = "") -> list[str]:
    """One hostname per line from subfinder -silent. Keep valid, deduped hostnames,
    and when a root domain is given, only ones that belong to it."""
    root = root.strip().lower().lstrip(".")
    seen: set[str] = set()
    hosts: list[str] = []
    for line in output.splitlines():
        host = line.strip().lower().rstrip(".")
        if not host or host in seen:
            continue
        if not _HOSTNAME_RE.match(host):
            continue
        if root and host != root and not host.endswith("." + root):
            continue
        seen.add(host)
        hosts.append(host)
    return hosts
