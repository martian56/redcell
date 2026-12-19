"""Operator interaction and run control: questions to the operator, pause, stop and interrupt."""

from __future__ import annotations

import asyncio
import json

from ... import steer
from ...bus import chat_channel, control_channel
from ...db import session_scope
from ...logs import get_logger
from ...repositories import chat as chat_repo
from ...repositories import runs as runs_repo
from .executor import merge_playbook_names, operator_playbooks_note


class ControlMixin:
    async def _message_operator(self, text: str) -> dict:
        """Send a non-blocking message to the operator in the chat."""
        text = (text or "").strip()
        if not text:
            return {"error": "text is required"}
        async with session_scope() as s:
            msg = await chat_repo.create(s, self.run_id, "assistant", text)
            payload = {"id": msg.id, "runId": self.run_id, "role": "assistant",
                       "text": text, "options": None, "attachments": None,
                       "priority": False, "ts": msg.ts}
        await self.bus.publish_json(chat_channel(self.run_id), payload)
        self._last_chat_text = text
        return {"sent": True}

    async def _ask_operator(self, question: str, options: list[str] | None) -> str | None:
        async with session_scope() as s:
            msg = await chat_repo.create(s, self.run_id, "assistant", question, options)
            payload = {"id": msg.id, "runId": self.run_id, "role": "assistant",
                       "text": question, "options": options, "ts": msg.ts}
        await self.bus.publish_json(chat_channel(self.run_id), payload)
        self._last_chat_text = question
        await steer.set_awaiting(self.run_id, True)
        try:
            return await self._await_operator(timeout=600)
        finally:
            await steer.set_awaiting(self.run_id, False)

    async def _await_operator(self, timeout: float) -> str | None:
        async def wait() -> str | None:
            async for payload in self.bus.subscribe(chat_channel(self.run_id)):
                try:
                    data = json.loads(payload)
                except Exception:
                    continue
                if data.get("role") == "operator":
                    text = data.get("text")
                    attached = await self._accept_operator_playbooks(data.get("playbooks"))
                    if attached:
                        self._answered_playbooks = merge_playbook_names(
                            list(getattr(self, "_answered_playbooks", None) or []), attached)
                        text = f"{text or ''}\n{operator_playbooks_note(attached)}".strip()
                    return text
            return None

        try:
            return await asyncio.wait_for(wait(), timeout=timeout)
        except TimeoutError:
            await self._event("orchestrator", "steer", "operator did not answer; proceeding conservatively")
            return None

    async def _watch_control(self) -> None:
        try:
            async for raw in self.bus.subscribe(control_channel(self.run_id)):
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                action = msg.get("action")
                if action in ("stop", "interrupt", "wake"):
                    self._wake_event().set()
                if action == "vpn_reconnect" and hasattr(self, "_vpn_recover"):
                    task = asyncio.create_task(self._vpn_recover("operator asked to reconnect", manual=True))
                    self._listener_tasks.append(task)
                if action == "vpn_disconnect" and hasattr(self, "_vpn_operator_disconnect"):
                    self._listener_tasks.append(asyncio.create_task(self._vpn_operator_disconnect()))
                if action in ("stop", "interrupt"):
                    if action == "stop":
                        self._stop_requested = True
                    for task in list(self._cmd_tasks):
                        if not task.done():
                            task.cancel()
        except asyncio.CancelledError:
            raise
        except Exception:
            get_logger("engine.control").exception("control watch error for run %s", self.run_id)

    def _wake_event(self) -> asyncio.Event:
        event = getattr(self, "_wake", None)
        if event is None:
            event = self._wake = asyncio.Event()
        return event

    async def _gate(self) -> None:
        while True:
            async with session_scope() as s:
                run = await runs_repo.get(s, self.run_id)
                status = run.status if run else "stopped"
            if status != "paused":
                return
            await asyncio.sleep(0.5)

    async def _stopped(self) -> bool:
        if self._stop_requested or self._budget_exhausted or getattr(self, "_objective_met", False):
            return True
        async with session_scope() as s:
            run = await runs_repo.get(s, self.run_id)
        return run is None or run.status == "stopped"
