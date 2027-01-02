"""Messages sent while a finished run is still answering wait for their turn."""

import asyncio
from types import SimpleNamespace

import pytest
from app import background
from app.routers import resources
from redcell_core.schemas import ChatSendInput

RUN = "run-1"


class _Chat:
    def __init__(self, status="completed"):
        self.run = SimpleNamespace(id=RUN, kind="engagement", session_id="ses-1", status=status, tokens=0,
                                   budget_tokens=0)
        self.queue = []
        self.log = []
        self.holder = None
        self.awaiting = None
        self.release = {}

    async def begin(self, rid):
        if self.holder:
            return None
        self.holder = object()
        return self.holder

    async def end(self, rid, turn):
        if self.holder is turn:
            self.holder = None

    async def answer(self, rid, text, **kw):
        self.log.append(f"start {text}")
        await self.release.setdefault(text, asyncio.Event()).wait()
        self.log.append(f"reply {text}")

    def let_go(self, text):
        self.release.setdefault(text, asyncio.Event()).set()


@pytest.fixture
def chat(monkeypatch):
    c = _Chat()
    sent = iter(range(1, 100))

    async def nothing(*a, **k):
        return None

    async def add(s, rid, text, *, attachments=None, priority=False, playbooks=None):
        row = SimpleNamespace(id=f"q{next(sent)}", run_id=rid, role="operator", text=text, attachments=attachments,
                              priority=priority, playbooks=playbooks or None, ts="2027-01-01T00:00:00+00:00")
        c.queue.append(row)
        return row

    async def create(s, rid, role, text, *, attachments=None, priority=False, playbooks=None):
        return SimpleNamespace(id=f"m{next(sent)}", run_id=rid, role=role, text=text, options=None, card=None,
                               attachments=attachments, priority=priority, playbooks=playbooks or None,
                               ts="2027-01-01T00:00:00+00:00", queued=False)

    async def get_run(s, rid):
        return c.run

    async def deliver(s, rid):
        return c.queue.pop(0) if c.queue else None

    async def waiting(s, rid):
        return bool(c.queue)

    async def held(rid):
        return c.holder is not None

    async def token(rid):
        return c.awaiting

    async def claim(rid, value):
        taken, c.awaiting = c.awaiting is not None and c.awaiting == value, None
        return taken

    async def push(rid, text, **kw):
        c.log.append(f"steer {text}")
        return True

    class _Scope:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(resources, "_get_run", get_run)
    monkeypatch.setattr(resources, "session_scope", _Scope)
    monkeypatch.setattr(resources, "_answer_chat", c.answer)
    monkeypatch.setattr(resources, "QUEUE_POLL", 0.01)
    monkeypatch.setattr(resources, "publish_message", nothing)
    monkeypatch.setattr(resources.bus, "publish_json", nothing)
    monkeypatch.setattr(resources.chat_repo, "create", create)
    monkeypatch.setattr(resources.chat_queue, "add", add)
    monkeypatch.setattr(resources.chat_queue, "deliver_next", deliver)
    monkeypatch.setattr(resources.chat_queue, "waiting", waiting)
    monkeypatch.setattr(resources.steer, "begin_answering", c.begin)
    monkeypatch.setattr(resources.steer, "end_answering", c.end)
    monkeypatch.setattr(resources.steer, "answering", held)
    monkeypatch.setattr(resources.steer, "awaiting_token", token)
    monkeypatch.setattr(resources.steer, "clear_awaiting_if", claim)
    monkeypatch.setattr(resources.steer, "push_steer", push)
    return c


async def _send(text, **body):
    async def commit():
        return None

    return await resources.chat_send(RUN, ChatSendInput(text=text, **body), SimpleNamespace(commit=commit))


async def _until(check):
    async with asyncio.timeout(3):
        while not check():
            await asyncio.sleep(0.01)


async def test_each_message_gets_its_own_reply_in_the_order_sent(chat):
    first = await _send("one")
    await _until(lambda: chat.log == ["start one"])
    second, third = await _send("two"), await _send("three")
    assert (first.queued, second.queued, third.queued) == (False, True, True)
    await asyncio.sleep(0.05)
    assert chat.log == ["start one"]
    for text in ("one", "two", "three"):
        chat.let_go(text)
    await asyncio.wait_for(background.drain(), 3)
    assert chat.log == ["start one", "reply one", "start two", "reply two", "start three", "reply three"]
    assert chat.holder is None


async def test_a_message_taken_back_is_never_answered(chat):
    await _send("one")
    await _send("two")
    chat.queue.clear()
    chat.let_go("one")
    await asyncio.wait_for(background.drain(), 3)
    assert chat.log == ["start one", "reply one"]


async def test_a_live_run_gets_every_message_at_once_and_in_order(chat):
    chat.run.status = "running"
    sent = [await _send(text) for text in ("one", "two", "three")]
    assert not any(m.queued for m in sent)
    assert [line for line in chat.log if line.startswith("steer")] == ["steer one", "steer two", "steer three"]
    for text in ("one", "two", "three"):
        chat.let_go(text)
    await asyncio.wait_for(background.drain(), 3)


async def test_priority_on_a_live_run_does_not_wait_behind_the_queue(chat):
    chat.run.status = "running"
    chat.holder = object()
    assert (await _send("later")).queued is True
    assert (await _send("now", priority=True)).queued is False
    assert "steer now" in chat.log
    chat.holder = None
    chat.let_go("later")
    chat.let_go("now")
    await asyncio.wait_for(background.drain(), 3)


async def test_a_message_that_loses_an_open_question_to_another_is_still_passed_on(chat, monkeypatch):
    chat.run.status = "running"
    chat.awaiting = "question"

    async def both_saw_it(rid):
        return "question"

    monkeypatch.setattr(resources.steer, "awaiting_token", both_saw_it)
    chat.let_go("the first host")
    chat.let_go("and be quiet")
    await _send("the first host")
    await _send("and be quiet")
    await asyncio.wait_for(background.drain(), 3)
    assert chat.log == ["start and be quiet", "reply and be quiet"]
