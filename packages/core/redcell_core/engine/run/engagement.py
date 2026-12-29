"""Engagement mode enforcement, the mode raise, the engine's own record of the run and the closing summary."""

from __future__ import annotations

from typing import Any

from ...db import session_scope
from ...logs import get_logger
from ...repositories import findings as findings_repo
from ...repositories import listeners as listeners_repo
from ...repositories import runs as runs_repo
from ...repositories import shells as shells_repo
from ...repositories import target_artifacts as target_artifacts_repo
from .. import engagement
from ..engagement import FULL, EngagementMode, is_restricted

ENGAGEMENT_KEY = "engagement"

_FOOTHOLD_TOOLS = {
    "start_listener": "starting a listener to catch a reverse shell",
    "open_pivot": "pivoting through a foothold",
    "shell_exec": "running commands on a foothold (reverse shell)",
}

_SEVERITIES = ("critical", "high", "medium", "low", "info")


class EngagementMixin:
    def _apply_engagement(self, em: EngagementMode) -> None:
        self._detected_engagement_mode = em.mode
        self._engagement_mode = em.mode
        self._engagement_reason = em.describe() if em.mode != FULL else ""
        engagement.set_run_mode(self.run_id, em.mode)

    def _restore_engagement(self, detected: EngagementMode, stored: Any) -> bool:
        if isinstance(stored, dict):
            mode = stored.get("mode")
            if (stored.get("detected") == detected.mode and isinstance(mode, str)
                    and engagement.is_raise(detected.mode, mode)):
                reason = stored.get("reason")
                if not isinstance(reason, str) or not reason.strip():
                    reason = f"raised from {detected.mode} by the operator during the run"
                else:
                    reason = reason.strip()
                self._detected_engagement_mode = detected.mode
                self._engagement_mode = mode
                self._engagement_reason = reason
                engagement.set_run_mode(self.run_id, mode)
                return True
        self._apply_engagement(detected)
        return False

    async def _save_engagement(self, detected: str, mode: str, reason: str) -> None:
        async with session_scope() as s:
            await runs_repo.merge_planner(s, self.run_id, {
                ENGAGEMENT_KEY: {"detected": detected, "mode": mode, "reason": reason},
            })

    async def _announce_engagement(self) -> None:
        if not is_restricted(self._engagement_mode):
            return
        await self._event("orchestrator", "steer", f"engagement mode: {self._engagement_reason}. "
                          "Actions outside this mode are blocked; the agent must ask the operator to raise it.")

    def _engagement_constraints(self, audience: str = "orchestrator") -> str:
        return engagement.constraints_block(self._engagement_mode, self._engagement_reason,
                                            self.instruction, self.roe, audience=audience)

    def _orchestrator_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        tools = self._kindspec.orchestrator_tools(tools)
        if is_restricted(self._engagement_mode):
            return tools
        return [t for t in tools if t["function"]["name"] != "request_mode_change"]

    async def _engagement_refuse(self, source: str, what: str, reason: str,
                                 audience: str = "executor") -> str:
        mode = self._engagement_mode
        self._blocked_actions += 1
        await self._event(source, "steer", f"blocked by engagement mode ({mode}): {reason}: {what[:100]}")
        text = f"blocked by the operator's engagement mode ({mode}): {reason} is not allowed in this run. "
        if audience == "orchestrator":
            text += ("Stay inside the mode. If you believe this step is needed, call request_mode_change "
                     "with the mode you need and the reason; only the operator can raise it.")
        else:
            text += ("Do not try another way around it. If you believe this step is needed, say so in your "
                     "report so the orchestrator can ask the operator.")
        return text

    async def _foothold_block(self, name: str, source: str, audience: str) -> str | None:
        if not is_restricted(self._engagement_mode) or name not in _FOOTHOLD_TOOLS:
            return None
        return await self._engagement_refuse(source, name, _FOOTHOLD_TOOLS[name], audience)

    async def _request_mode_change(self, args: dict[str, Any]) -> dict[str, Any]:
        requested = str(args.get("mode", "")).strip().lower()
        reason = str(args.get("reason", "")).strip()
        current = self._engagement_mode
        if requested not in engagement.MODES:
            return {"error": f"mode must be one of {', '.join(engagement.MODES)}"}
        if not engagement.is_raise(current, requested):
            return {"approved": False, "mode": current,
                    "note": f"the engagement mode is already {current}; nothing to raise"}
        if not reason:
            return {"error": "reason is required: say what you need to do and why"}
        question = (f"This run is in {current} mode ({self._engagement_reason}). The orchestrator asks to "
                    f"raise it to {requested} for the rest of the run. Reason: {reason}\nAllow this?")
        reply = await self._ask_operator(question, ["Allow", "Keep the current mode"])
        if not engagement.is_affirmative(reply):
            await self._event("orchestrator", "steer",
                              f"engagement mode stays {current}: the operator did not approve {requested}")
            return {"approved": False, "mode": current, "operator_reply": reply,
                    "note": "the operator did not approve; stay inside the current mode"}
        baseline = getattr(self, "_detected_engagement_mode", None) or current
        raised_reason = f"raised from {current} by the operator during the run"
        try:
            await self._save_engagement(baseline, requested, raised_reason)
        except Exception:
            get_logger("engine.engagement").warning("could not store the engagement mode for run %s",
                                                    self.run_id, exc_info=True)
            try:
                await self._event("orchestrator", "steer",
                                  f"engagement mode stays {current}: could not save the approval for {requested}")
            except Exception:
                get_logger("engine.engagement").warning(
                    "could not emit engagement save failure event for run %s", self.run_id, exc_info=True)
            return {"approved": False, "mode": current, "operator_reply": reply,
                    "error": f"could not persist engagement mode {requested}; try again"}
        self._detected_engagement_mode = baseline
        self._engagement_mode = requested
        self._engagement_reason = raised_reason
        engagement.set_run_mode(self.run_id, requested)
        await self._event("orchestrator", "steer",
                          f"engagement mode raised from {current} to {requested} by the operator")
        out: dict[str, Any] = {"approved": True, "mode": requested, "operator_reply": reply}
        if is_restricted(requested):
            out["constraints"] = self._engagement_constraints("orchestrator")
        else:
            out["note"] = ("the operator lifted the engagement mode limits for the rest of this run; the "
                           "rules of engagement and the scope still apply")
        return out

    def _access_reminder(self, report_text: str) -> str | None:
        if not is_restricted(self._engagement_mode):
            return None
        hit = engagement.access_mention(report_text)
        if not hit:
            return None
        return (f"[REDCELL engagement reminder] That executor report mentions new access ({hit}). The "
                f"engagement mode is still {self._engagement_mode}: do not use that access beyond what the "
                "mode allows, and do not delegate follow-up that needs a blocked action.\n"
                + self._engagement_constraints("orchestrator"))

    async def _refuse_caught_shell(self, shell_id: str, remote: str) -> None:
        mode = self._engagement_mode
        async with session_scope() as s:
            sh = await shells_repo.get(s, shell_id)
            if sh is not None:
                sh.label = f"revsh {remote} (closed: engagement mode {mode})"
                sh.remote_addr = remote
                sh.status = "closed"
        self._blocked_actions += 1
        engagement.note_refused_shell(self.run_id)
        await self._event("listener", "net", f"closed a reverse shell from {remote} without using it: the "
                          f"engagement mode ({mode}) does not allow shells")

    async def _run_facts(self) -> dict[str, Any]:
        async with session_scope() as s:
            shells = await shells_repo.list_for_session(s, self.session_id, kind="reverse")
            listeners = await listeners_repo.list_for_session(s, self.session_id, status="listening")
            findings = await findings_repo.list_for_session(s, self.session_id)
            changes = await target_artifacts_repo.outstanding(s, self.session_id)
        caught = [sh for sh in shells if sh.remote_addr]
        run_findings = [f for f in findings if f.run_id == self.run_id]
        by_severity = {sev: 0 for sev in _SEVERITIES}
        for f in run_findings:
            by_severity[f.severity] = by_severity.get(f.severity, 0) + 1
        running = [t for t in self._executor_tasks if not t.done()]
        vpn = self._vpn_facts() if hasattr(self, "_vpn_facts") else None
        facts = {
            "engagement_mode": self._engagement_mode,
            "engagement_mode_reason": self._engagement_reason or "default, no limiting phrase found",
            "reverse_shells_caught": {
                "count": len(caught),
                "shells": [{"id": sh.id, "remote": sh.remote_addr, "status": sh.status,
                            "recorded_at": sh.created_at} for sh in caught[:20]],
            },
            "reverse_shells_closed_by_engagement_mode": engagement.refused_shells(self.run_id),
            "listeners_open": [{"id": ls.id, "bind": ls.bind, "shells_caught": ls.sessions_count}
                               for ls in listeners[:20]],
            "executors_running": {"count": len(running),
                                  "names": [t.get_name().removeprefix("executor:") for t in running]},
            "findings_this_run": {"total": len(run_findings), "by_severity": by_severity},
            "findings_this_session": len(findings),
            "blocked_actions": self._blocked_actions,
            "target_changes_still_present": [{"id": a.id, "kind": a.kind, "host": a.host, "location": a.location,
                                              "status": a.status} for a in changes[:20]],
            "note": ("This is REDCELL's own record (shells and listeners cover the whole session). Base "
                     "anything you tell the operator about what did or did not happen on it."),
        }
        if vpn:
            facts["vpn"] = vpn
        return facts

    async def _post_closing_summary(self, summary: str) -> None:
        text = (summary or "").strip()
        if not text:
            return
        last = getattr(self, "_last_chat_text", None)
        if last is not None and " ".join(last.split()) == " ".join(text.split()):
            return
        try:
            await self._message_operator(text)
        except Exception:
            get_logger("engine.engagement").warning("could not post the closing summary for run %s",
                                                    self.run_id, exc_info=True)
