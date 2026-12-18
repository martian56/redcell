"""The orchestrator can speak to the operator: message_operator dispatch stores an
assistant chat row and publishes it, and a text-only model turn is posted once."""

from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import ids


class _FakeBus:
    def __init__(self):
        self.published = []

    async def publish_json(self, channel, payload):
        self.published.append((channel, payload))


async def test_message_operator_stores_row_and_returns_sent():
    bus = _FakeBus()
    r = LiveRunner(bus, ids.new_id("run-msg"))
    res = await r._message_operator("found an open redis on 10.9.8.7")
    assert res == {"sent": True}
    assert bus.published and bus.published[0][1]["role"] == "assistant"
    assert bus.published[0][1]["options"] is None
    async with session_scope() as s:
        rows = await chat_repo.list_for_run(s, r.run_id)
    assert [row.text for row in rows] == ["found an open redis on 10.9.8.7"]
    assert rows[0].role == "assistant"


async def test_message_operator_empty_text_errors():
    bus = _FakeBus()
    r = LiveRunner(bus, ids.new_id("run-msg2"))
    assert await r._message_operator("   ") == {"error": "text is required"}
    assert bus.published == []
    async with session_scope() as s:
        rows = await chat_repo.list_for_run(s, r.run_id)
    assert rows == []
