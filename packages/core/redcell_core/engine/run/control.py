"""Operator interaction and run control: questions to the operator, pause, stop and interrupt."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time

from ... import steer
from ...bus import chat_channel, control_channel
from ...db import session_scope
from ...logs import get_logger
from ...repositories import chat as chat_repo
from ...repositories import notifications as notifications_repo
from ...repositories import runs as runs_repo
from ...repositories import sessions as sessions_repo
from ...signing import nonce_if_valid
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
        ready = asyncio.Event()
        answer = asyncio.ensure_future(self._await_answer(600, ready))
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(ready.wait(), timeout=10)
            await steer.set_awaiting(self.run_id, True, message_id=msg.id, asked_at=msg.ts, question=question)
            await self.bus.publish_json(chat_channel(self.run_id), payload)
            self._last_chat_text = question
            await self._notify_question(question, msg.id)
            return await self._answer_or_stop(answer)
        finally:
            if not answer.done():
                answer.cancel()
            await steer.set_awaiting(self.run_id, False)

    async def _notify_question(self, question: str, message_id: str) -> None:
        session_id = getattr(self, "session_id", None)
        try:
            async with session_scope() as s:
                session = await sessions_repo.get(s, session_id) if session_id else None
                name = session.name if session else "A run"
                link = (f"sessions/{session_id}?run={self.run_id}&ask={message_id}" if session_id else None)
                await notifications_repo.notify(
                    s,
                    kind="operator_question",
                    title="A run is waiting for your answer",
                    body=f"{name}: {' '.join(question.split())[:160]}",
                    link=link,
                )
        except Exception:
            get_logger("engine.control").warning("could not notify about the question in run %s",
                                                 self.run_id, exc_info=True)

    async def _stop_seen(self) -> None:
        while not getattr(self, "_stop_requested", False):
            await asyncio.sleep(0.5)

    async def _await_operator(self, timeout: float) -> str | None:
        return await self._answer_or_stop(asyncio.ensure_future(self._await_answer(timeout)))

    async def _answer_or_stop(self, answer: asyncio.Future) -> str | None:
        stopped = asyncio.ensure_future(self._stop_seen())
        try:
            done, _ = await asyncio.wait({answer, stopped}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (answer, stopped):
                if not task.done():
                    task.cancel()
        return answer.result() if answer in done else None

    def _subscribe_ready(self, channel: str, ready: asyncio.Event | None):
        if ready is None:
            return self.bus.subscribe(channel)
        try:
            return self.bus.subscribe(channel, ready=ready)
        except TypeError:
            ready.set()
            return self.bus.subscribe(channel)

    async def _await_answer(self, timeout: float, ready: asyncio.Event | None = None) -> str | None:
        channel, since = chat_channel(self.run_id), time.time()
        used = self.__dict__.setdefault("_used_answers", set())

        async def wait() -> str | None:
            async for payload in self._subscribe_ready(channel, ready):
                try:
                    data = json.loads(payload)
                except Exception:
                    continue
                if isinstance(data, dict) and data.get("role") == "operator":
                    nonce = nonce_if_valid(channel, data, since=since)
                    if nonce is None or nonce in used:
                        get_logger("engine.control").warning(
                            "ignored an operator answer without a valid signature in run %s", self.run_id)
                        continue
                    used.add(nonce)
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

    STATUS_POLL_SEC = 2.0

    def _signal_stop(self) -> None:
        self._stop_requested = True
        self._wake_event().set()
        self._gate_event().set()
        for task in list(self._cmd_tasks):
            if not task.done():
                task.cancel()

    async def _saved_status(self) -> str | None:
        async with session_scope() as s:
            run = await runs_repo.get(s, self.run_id)
        return run.status if run else None

    async def _watch_status(self) -> None:
        try:
            while not self._stop_requested:
                await asyncio.sleep(self.STATUS_POLL_SEC)
                if self._stop_requested:
                    return
                try:
                    status = await self._saved_status()
                except Exception:
                    get_logger("engine.control").warning("could not check saved status of run %s", self.run_id)
                    continue
                if status in (None, "stopped", "failed"):
                    self._signal_stop()
                    return
        except asyncio.CancelledError:
            raise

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
                if action in ("resume", "stop"):
                    self._gate_event().set()
                if action == "vpn_reconnect" and hasattr(self, "_vpn_recover"):
                    task = asyncio.create_task(self._vpn_recover("operator asked to reconnect", manual=True))
                    self._listener_tasks.append(task)
                if action == "vpn_disconnect" and hasattr(self, "_vpn_operator_disconnect"):
                    self._listener_tasks.append(asyncio.create_task(self._vpn_operator_disconnect()))
                if action == "stop":
                    self._signal_stop()
                elif action == "interrupt":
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

    def _gate_event(self) -> asyncio.Event:
        event = getattr(self, "_gate_wake", None)
        if event is None:
            event = self._gate_wake = asyncio.Event()
        return event

    async def _gate(self) -> None:
        while True:
            gate = self._gate_event()
            gate.clear()
            status = await self._saved_status() or "stopped"
            if status != "paused":
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(gate.wait(), timeout=0.5)

    async def _stopped(self) -> bool:
        if self._stop_requested or self._budget_exhausted or getattr(self, "_objective_met", False):
            return True
        status = await self._saved_status()
        return status in (None, "stopped", "failed")
