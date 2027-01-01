"""Context building for agents: prior progress, delegate state, engagement memory and installed tools."""

from __future__ import annotations

from ...db import session_scope
from ...repositories import events as events_repo
from ...repositories import findings as findings_repo
from ...repositories import hosts as hosts_repo
from ...repositories import loot as loot_repo
from ...repositories import memory as memory_repo
from ...repositories import target_artifacts as target_artifacts_repo
from ..engagement import FULL, is_restricted
from .artifacts import outstanding_note
from .support import summarize_progress

# Order is the order they are listed back to the model.
_PROBE_TOOLS = (
    "nmap", "masscan", "smbclient", "smbmap", "enum4linux", "enum4linux-ng",
    "netexec", "rpcclient", "ldapsearch", "redis-cli", "nuclei", "ffuf",
    "gobuster", "feroxbuster", "sqlmap", "nikto", "hydra", "wpscan", "ss",
)


def _parse_tool_probe(output: str, candidates: tuple[str, ...]) -> list[str]:
    present = {line.strip() for line in output.splitlines() if line.strip()}
    return [t for t in candidates if t in present]


ASKED_MAX = 200


class ContextMixin:
    async def _available_tools(self) -> str:
        """Probe the execution environment once for the common tools and cache the
        result, so executors are told what is installed instead of discovering it."""
        if self._tool_catalog is not None:
            return self._tool_catalog
        self._tool_catalog = ""
        try:
            probe = "for t in " + " ".join(_PROBE_TOOLS) + "; do command -v \"$t\" >/dev/null 2>&1 && echo \"$t\"; done"
            res = await self._exec(probe)
            self._tool_catalog = ", ".join(_parse_tool_probe(res.output or "", _PROBE_TOOLS))
        except Exception:
            self._tool_catalog = ""
        return self._tool_catalog

    async def _capture_engagement_memory(self) -> None:
        async with session_scope() as s:
            findings = await findings_repo.list_for_session(s, self.session_id)
            hosts = await hosts_repo.list_for_session(s, self.session_id)
            events = await events_repo.list_for_run(s, self.run_id, limit=100)

        findings = [f for f in findings if getattr(f, "status", "") != "dismissed"]

        summary_parts = [f"Run: {self.run_name}"]
        asked = self._objective_state().text or (self.instruction or "").strip() or (self.brief or "").strip()
        if asked:
            summary_parts.append(f"Asked for: {' '.join(asked.split())[:ASKED_MAX]}")
        summary_parts.append(f"Kind: {self.kind}")
        summary_parts.append(f"Scope: {', '.join(self.scope)}")
        if getattr(self, "exclusions", None):
            summary_parts.append(f"Exclusions: {', '.join(self.exclusions)}")
        if findings:
            summary_parts.append(
                f"Findings ({len(findings)}): "
                + "; ".join(f"{f.title} ({f.severity})" for f in findings[:10])
            )
        if hosts:
            techs: set[str] = set()
            for h in hosts:
                for t in h.tech or []:
                    techs.add(str(t))
            if techs:
                summary_parts.append(f"Tech stack: {', '.join(list(techs)[:15])}")

        tool_events = [e for e in events if e.type == "tool"]
        if tool_events:
            summary_parts.append(f"Tools used: {len(tool_events)} executions")

        summary = "\n".join(summary_parts)

        embedding = await self._embed(summary)

        async with session_scope() as s:
            await memory_repo.create_memory(s, {
                "session_id": self.session_id,
                "run_id": self.run_id,
                "summary": summary,
                "category": self.kind,
                "tags": list(dict.fromkeys(f.severity for f in findings)) if findings else [],
                "embedding": embedding,
            })

    async def _retrieve_relevant_memories(self) -> str:
        query = await self._plan_query()
        embedding = await self._embed(query)
        memories = []
        if embedding:
            async with session_scope() as s:
                memories = await memory_repo.relevant_memories(s, embedding, self.session_id, limit=3)
        notes = await self._use_knowledge("plan", "orchestrator", self._objective_state().text or self.run_name,
                                          query, embedding)
        parts = []
        if memories:
            parts.append("Summaries of earlier runs in this session:")
            parts += [f"- {m.summary[:300]}" for m in memories]
        if notes:
            parts.append(notes)
        return "\n".join(parts)

    async def _prior_progress(self) -> str | None:
        async with session_scope() as s:
            findings = await findings_repo.list_for_session(s, self.session_id)
            hosts = await hosts_repo.list_for_session(s, self.session_id)
            loot = await loot_repo.list_for_session(s, self.session_id)
            changes = await target_artifacts_repo.outstanding(s, self.session_id)
        parts = [p for p in (summarize_progress(findings, hosts, loot), outstanding_note(changes)) if p]
        return "\n".join(parts) or None

    async def _delegate_context(self) -> str:
        """Engagement state handed to each executor so it reuses known hosts and
        credentials instead of rediscovering them, and sprays recovered creds."""
        async with session_scope() as s:
            findings = await findings_repo.list_for_session(s, self.session_id)
            hosts = await hosts_repo.list_for_session(s, self.session_id)
            loot = await loot_repo.list_for_session(s, self.session_id)
            changes = await target_artifacts_repo.outstanding(s, self.session_id)
        summary = "\n".join(p for p in (summarize_progress(findings, hosts, loot), outstanding_note(changes)) if p)
        if not summary:
            return ""
        creds = [x for x in loot if x.kind in ("credential", "hash", "token", "key") and x.value]
        if is_restricted(getattr(self, "_engagement_mode", FULL)):
            parts = ["Current engagement state (reuse these hosts and services instead of rediscovering "
                     "them):", summary]
            if creds:
                parts.append(f"{len(creds)} recovered credential(s) are on record. The engagement mode "
                             f"({self._engagement_mode}) does not allow using them to log in, cracking them, "
                             "or trying them against other hosts.")
            return "\n".join(parts)
        parts = ["Current engagement state (reuse these hosts, services, and credentials instead of "
                 "rediscovering them):", summary]
        if creds:
            parts.append("Recovered credentials you can reuse directly:")
            for x in creds[:20]:
                src = f" (from {x.source})" if x.source else ""
                parts.append(f"- {x.kind} {x.label}: {x.value}{src}")
            if hosts:
                parts.append("Credential reuse: try each recovered credential, hash, or token against the "
                             "other known hosts and services (SSH, SMB, web logins, databases). Record any "
                             "that work with record_loot and any resulting access with record_finding.")
        return "\n".join(parts)
