"""Sends a saved chat message to everyone who has the chat open."""

from __future__ import annotations

from .bus import Bus, chat_channel
from .models import ChatMessage
from .signing import signed


async def publish_message(bus: Bus, row: ChatMessage) -> None:
    channel = chat_channel(row.run_id)
    payload = {
        "id": row.id, "runId": row.run_id, "role": row.role, "text": row.text, "options": row.options,
        "attachments": row.attachments, "priority": row.priority, "playbooks": row.playbooks,
        "card": row.card, "ts": row.ts,
    }
    await bus.publish_json(channel, signed(channel, payload) if row.role == "operator" else payload)
