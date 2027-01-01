"""Settings the planner can read straight from the operator's words, used to seed a draft."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from ...attachments import SECOND_LEVEL
from ...schemas import SessionProposal

URL_RE = re.compile(r"https?://[^\s<>()\"'`]+", re.I)
GIT_RE = re.compile(r"(?:https?://)?(?:github\.com|gitlab\.com|bitbucket\.org)/[^\s<>()\"'`]+|[^\s<>()\"'`\[][^\s<>()\"'`]*\.git(?!/?[.:-]*\w)",
                    re.I)
CIDR_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?\b")
DOMAIN_RE = re.compile(r"\b(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}\b", re.I)
CODE_HOSTS = {"github.com", "gitlab.com", "bitbucket.org"}
_FILE_EXT = re.compile(r"\.(?:apk|aab|ipa|zip|txt|pdf|json|xml|py|js|ts|md|csv|log|png|jpe?g)$", re.I)


def uniq(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        it = raw.strip().rstrip(".,;)")
        if it and it not in seen:
            seen.add(it)
            out.append(it)
    return out


def domains_in(text: str) -> list[str]:
    return [d for d in uniq(DOMAIN_RE.findall(text or ""))
            if d.lower() not in CODE_HOSTS and not _FILE_EXT.search(d)]


def name_from_host(host: str) -> str | None:
    labels = [x for x in host.lstrip("*.").strip().lower().split(".") if x]
    if not labels:
        return None
    if all(x.replace("/", "").isdigit() for x in labels):
        return f"{host.strip()} assessment"
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL and labels[-3] != "www":
        labels.pop()
    sld = labels[-2] if len(labels) >= 2 else labels[0]
    return f"{sld.capitalize()} assessment"


def provisional_name(text: str) -> str:
    text = (text or "").strip()
    urls = uniq(URL_RE.findall(text))
    domains = domains_in(text)
    cidrs = uniq(CIDR_RE.findall(text))
    host = domains[0] if domains else (urlparse(urls[0]).hostname if urls else (cidrs[0] if cidrs else None))
    if host:
        named = name_from_host(host)
        if named:
            return named
    words = re.sub(r"\s+", " ", text).split(" ")
    short = " ".join(words[:6]).strip(" .,:;")
    if not short:
        return "New session"
    if len(words) > 6:
        short += "..."
    return short[:1].upper() + short[1:80]


def enrich_proposal(proposal: SessionProposal | None, operator_text: str) -> SessionProposal | None:
    """Fill any fields the model left blank from targets found in the operator's text."""
    text = operator_text or ""
    urls = uniq(URL_RE.findall(text))
    cidrs = uniq(CIDR_RE.findall(text))
    git = GIT_RE.search(text)
    domains = domains_in(text)

    name = client = brief = source = roe = kind = None
    scope: list[str] = []
    targets: list[str] = []
    if proposal is not None:
        name, client, brief = proposal.name, proposal.client, proposal.brief
        source, roe, kind = proposal.source, proposal.roe, proposal.kind
        scope, targets = list(proposal.scope), list(proposal.targets)

    if kind not in ("code", "network", "general", "osint", "mobile"):
        kind = "code" if git else ("network" if (domains or cidrs or urls) else None)

    if kind == "code":
        if not source:
            source = git.group(0) if git else (urls[0] if urls else None)
    elif kind in ("network", "general", "osint"):
        if not scope:
            scope = uniq(domains + cidrs)
        if not targets:
            targets = urls or ([f"https://{domains[0]}"] if domains else [c for c in cidrs if "/" not in c])

    if not name:
        host = domains[0] if domains else (urlparse(urls[0]).hostname if urls else (cidrs[0] if cidrs else None))
        if host:
            name = name_from_host(host)

    if not any([name, client, brief, source, roe, scope, targets]) and kind is None:
        return None
    return SessionProposal(
        name=name, client=client, kind=kind, source=source,
        scope=scope, targets=targets, roe=roe, brief=brief,
    )
