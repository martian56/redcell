"""Messages sent while a finished run is still answering wait for their turn."""

import asyncio
import contextlib
from types import SimpleNamespace

import pytest
from app import background
from app.routers import planning, resources
from fastapi import HTTPException
from redcell_core.schemas import ChatSendInput, StopReplyInput

RUN = "run-1"
ANSWER_CHAT = resources._answer_chat
BEGIN_ANSWERING = resources.steer.begin_answering


class _Chat:
    def __init__(self, status="completed"):
        self.run = SimpleNamespace(id=RUN, kind="engagement", session_id="ses-1", status=status, tokens=0,
                                   budget_tokens=0)
        self.queue = []
        self.unanswered = []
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

    async def deliver(s, rid, keep=False):
        msg = c.queue.pop(0) if c.queue else None
        if msg and keep:
            c.unanswered.append(msg)
        return msg

    async def hold(s, msg):
        c.unanswered.append(msg)

    async def unanswered(s, rid):
        return c.unanswered[0] if c.unanswered else None

    async def answered(s, mid):
        c.unanswered = [m for m in c.unanswered if m.id != mid]

    async def waiting(s, rid):
        return bool(c.queue or c.unanswered)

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
    monkeypatch.setattr(resources.chat_queue, "hold", hold)
    monkeypatch.setattr(resources.chat_queue, "unanswered", unanswered)
    monkeypatch.setattr(resources.chat_queue, "answered", answered)
    monkeypatch.setattr(resources.chat_queue, "waiting", waiting)
    monkeypatch.setattr(resources.steer, "begin_answering", c.begin)
    monkeypatch.setattr(resources.steer, "wait_to_answer", c.begin)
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


async def test_an_outage_does_not_let_two_workers_answer_the_queue_at_once(chat, monkeypatch):
    chat.queue = [SimpleNamespace(id=f"q-{text}", text=text, attachments=None, priority=False, playbooks=None)
                  for text in ("one", "two")]

    async def unrecorded(rid):
        return object()

    monkeypatch.setattr(resources.steer, "begin_answering", unrecorded)
    workers = [background.spawn(resources._answer_waiting(RUN)) for _ in range(2)]
    await _until(lambda: chat.log)
    await asyncio.sleep(0.05)
    assert chat.log == ["start one"]
    chat.let_go("one")
    chat.let_go("two")
    await asyncio.wait_for(asyncio.gather(*workers), 3)
    assert chat.log == ["start one", "reply one", "start two", "reply two"]


async def test_a_reply_cut_off_by_a_shutdown_is_given_after_the_restart(chat, monkeypatch):
    await _send("one")
    await _send("two")
    await _send("three")
    chat.let_go("one")
    await _until(lambda: "start two" in chat.log)
    await background.shutdown(grace=0.01)
    assert [m.text for m in chat.queue] == ["three"] and chat.holder is None
    chat.log.clear()
    chat.let_go("two")
    chat.let_go("three")

    async def runs_waiting(s):
        return [RUN] if chat.queue or chat.unanswered else []

    monkeypatch.setattr(resources.chat_queue, "runs_waiting", runs_waiting)
    await resources.resume_waiting_chats()
    await asyncio.wait_for(background.drain(), 3)
    assert chat.log == ["start two", "reply two", "start three", "reply three"]
    await resources.resume_waiting_chats()
    assert not background.pending()


async def test_a_reply_that_lost_the_chat_is_stopped_and_given_again(chat, monkeypatch):
    lost = iter([True])

    @contextlib.asynccontextmanager
    async def keeping(rid, turn):
        try:
            if not next(lost, False):
                yield
                return
            lease = asyncio.timeout(0.05)
            try:
                async with lease:
                    yield
            except TimeoutError:
                raise resources.steer.AnsweringLost(rid) from None
        finally:
            await chat.end(rid, turn)

    monkeypatch.setattr(resources.steer, "keeping_answering", keeping)
    await _send("one")
    await _until(lambda: chat.log == ["start one", "start one"])
    chat.let_go("one")
    await asyncio.wait_for(background.drain(), 3)
    assert chat.log == ["start one", "start one", "reply one"]
    assert chat.unanswered == [] and chat.holder is None


@pytest.fixture
def broken_answer(chat, monkeypatch):
    state = SimpleNamespace(down=True, steered=[], lines=[])
    monkeypatch.setattr(resources, "_answer_chat", ANSWER_CHAT)
    monkeypatch.setattr(resources, "QUEUE_RETRY", 0.01)

    async def run(s, rid):
        return chat.run

    async def line(rid, text, card=None, answers=None):
        if state.down:
            raise ConnectionError("database is down")
        state.lines.append(text)
        await resources._settle(answers)

    async def answer(rid, text):
        return {"text": f"Reply to {text}"}

    async def push(rid, text, **kw):
        state.steered.append(text)
        return True

    async def publish(channel, payload):
        if payload.get("action") and state.down:
            raise ConnectionError("redis is down")

    monkeypatch.setattr(resources.runs_repo, "get", run)
    monkeypatch.setattr(resources, "_post_assistant_line", line)
    monkeypatch.setattr(resources.steer, "push_steer", push)
    monkeypatch.setattr(resources.bus, "publish_json", publish)
    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", answer)
    return state


@pytest.mark.parametrize("direct", [True, False])
async def test_a_reply_that_could_not_be_saved_is_given_once_it_can_be(chat, broken_answer, direct):
    if direct:
        sent = await _send("one")
    else:
        sent = await resources.chat_queue.add(None, RUN, "one")
        background.spawn(resources._answer_waiting(RUN))
    await asyncio.sleep(0.1)
    assert [m.id for m in chat.unanswered] == [sent.id] and broken_answer.lines == []
    broken_answer.down = False
    await asyncio.wait_for(background.drain(), 3)
    assert broken_answer.lines == ["Reply to one"] and chat.unanswered == []


async def test_a_queued_message_that_answers_an_open_question_is_not_passed_on_too(chat, broken_answer, monkeypatch):
    chat.run.status = "running"
    chat.awaiting = "question"
    broken_answer.down = False
    shown = []

    async def show(bus, msg):
        shown.append((msg.text, chat.awaiting))

    monkeypatch.setattr(resources, "publish_message", show)
    await resources.chat_queue.add(None, RUN, "the first host")
    await resources.chat_queue.add(None, RUN, "and be quiet")
    await asyncio.wait_for(resources._answer_waiting(RUN), 3)
    assert shown == [("the first host", "question"), ("and be quiet", None)]
    assert broken_answer.steered == ["and be quiet"] and chat.unanswered == []


async def test_a_queued_message_nobody_was_shown_does_not_count_as_an_answer(chat, broken_answer, monkeypatch):
    chat.run.status = "running"
    chat.awaiting = "question"
    broken_answer.down = False

    async def lost(bus, msg):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(resources, "publish_message", lost)
    await resources.chat_queue.add(None, RUN, "the first host")
    await asyncio.wait_for(resources._answer_waiting(RUN), 3)
    assert broken_answer.steered == ["the first host"] and chat.awaiting == "question"


async def test_a_message_the_run_already_has_is_not_passed_on_again(chat, broken_answer):
    chat.run.status = "running"
    await resources.chat_queue.add(None, RUN, "one")
    await asyncio.wait_for(resources._answer_waiting(RUN), 3)
    assert broken_answer.steered == ["one"] and chat.unanswered == []


async def test_a_reply_settles_its_message_in_the_same_transaction(monkeypatch):
    done = []

    class _Scope:
        async def __aenter__(self):
            return "session"

        async def __aexit__(self, *exc):
            done.append("commit")
            return False

    async def create(s, rid, role, text, card=None):
        done.append((s, text))
        return SimpleNamespace(id="m2", ts="2027-01-01T00:00:00+00:00")

    async def answered(s, mid):
        done.append((s, mid))

    async def publish(channel, payload):
        done.append("shown")

    monkeypatch.setattr(resources, "session_scope", _Scope)
    monkeypatch.setattr(resources.chat_repo, "create", create)
    monkeypatch.setattr(resources.chat_queue, "answered", answered)
    monkeypatch.setattr(resources.bus, "publish_json", publish)
    await resources._post_assistant_line(RUN, "Here it is.", answers="m1")
    assert done == [("session", "Here it is."), ("session", "m1"), "commit", "shown"]


async def test_a_message_sent_during_an_outage_is_queued_and_answered_once_after_it(chat, monkeypatch):
    back = asyncio.Event()

    class _Down:
        async def set(self, *a, **k):
            raise ConnectionError("redis is down")

    async def wait(rid):
        await back.wait()
        return await chat.begin(rid)

    monkeypatch.setattr(resources.steer, "_r", _Down())
    monkeypatch.setattr(resources.steer, "begin_answering", BEGIN_ANSWERING)
    monkeypatch.setattr(resources.steer, "wait_to_answer", wait)
    sent = [await _send("one"), await _send("two")]
    assert all(m.queued for m in sent)
    await asyncio.sleep(0.05)
    assert chat.log == []
    back.set()
    chat.let_go("one")
    chat.let_go("two")
    await asyncio.wait_for(background.drain(), 3)
    assert chat.log == ["start one", "reply one", "start two", "reply two"]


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


@pytest.fixture
def stops(chat, monkeypatch):
    record = SimpleNamespace(stopped=[], published=[], lines=[])

    async def stop(rid, message_id):
        record.stopped.append(message_id)
        return True

    async def publish(channel, payload):
        record.published.append(payload)

    async def line(rid, text, card=None):
        record.lines.append((text, card))

    monkeypatch.setattr(resources.steer, "stop_reply", stop)
    monkeypatch.setattr(resources.bus, "publish_json", publish)
    monkeypatch.setattr(resources, "_post_assistant_line", line)
    return record


async def _stop(message_id=None):
    await resources.chat_stop(RUN, StopReplyInput(message_id=message_id), None)


async def test_stop_names_the_message_being_answered(chat, stops):
    chat.holder = object()
    chat.unanswered = [SimpleNamespace(id="m1")]
    await _stop("m1")
    assert stops.stopped == ["m1"]
    with pytest.raises(HTTPException) as late:
        await _stop("m0")
    assert late.value.status_code == 409 and stops.stopped == ["m1"]


async def test_stop_without_a_reply_in_progress_is_refused(chat, stops):
    chat.unanswered = [SimpleNamespace(id="m1")]
    with pytest.raises(HTTPException) as idle:
        await _stop()
    assert idle.value.status_code == 409 and stops.stopped == []


async def test_the_reply_in_progress_is_named_until_it_is_done(chat, stops):
    chat.unanswered = [SimpleNamespace(id="m1")]
    assert (await resources.chat_reply_in_progress(RUN, None)).message_id is None
    chat.holder = object()
    assert (await resources.chat_reply_in_progress(RUN, None)).message_id == "m1"


async def test_a_planning_reply_is_in_progress_until_the_turn_ends(chat, monkeypatch):
    chat.run.kind = "planning"
    turn = [True]

    async def message(s, run):
        return "m1"

    async def running(rid):
        return turn[0]

    monkeypatch.setattr(planning, "message_being_answered", message)
    monkeypatch.setattr(planning.steer, "planning_running", running)
    assert (await resources.chat_reply_in_progress(RUN, None)).message_id == "m1"
    turn[0] = False
    assert (await resources.chat_reply_in_progress(RUN, None)).message_id is None


async def test_stop_on_a_live_run_interrupts_commands_and_keeps_the_run(chat, stops):
    chat.run.status = "running"
    await _stop()
    assert stops.published == [{"action": "interrupt"}]
    assert stops.lines == [("Any running commands were cancelled. The run continues.", {"type": "stopped"})]
    assert stops.stopped == [] and chat.run.status == "running"


async def test_stop_after_a_resume_ends_the_reply_that_is_still_being_given(chat, stops):
    chat.run.status = "running"
    chat.holder = object()
    chat.unanswered = [SimpleNamespace(id="m1")]
    await _stop("m2")
    assert stops.stopped == [] and len(stops.published) == 1
    await _stop("m1")
    assert stops.stopped == ["m1"] and len(stops.published) == 2


@pytest.mark.parametrize("status", ["completed", "queued", "running", "paused"])
async def test_send_now_stops_the_reply_and_goes_ahead_of_the_others(chat, stops, monkeypatch, status):
    first = await _send("one")
    await _until(lambda: chat.log == ["start one"])
    await _send("two")
    third = await _send("three")
    chat.run.status = status

    async def to_front(s, rid, mid):
        row = next(r for r in chat.queue if r.id == mid)
        chat.queue.remove(row)
        chat.queue.insert(0, row)
        return True

    async def nothing(*a):
        return None

    monkeypatch.setattr(resources.chat_queue, "move_to_front", to_front)
    await resources.chat_send_queued(RUN, third.id, SimpleNamespace(commit=nothing, refresh=nothing))
    assert stops.stopped == [first.id]
    for text in ("one", "two", "three"):
        chat.let_go(text)
    await asyncio.wait_for(background.drain(), 3)
    assert [line for line in chat.log if line.startswith("start")] == ["start one", "start three", "start two"]


async def test_a_stopped_answer_posts_a_note_instead_of_the_reply(monkeypatch):
    lines = []

    class _Scope:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *exc):
            return False

    async def run(s, rid):
        return SimpleNamespace(id=rid, status="completed", tokens=0, budget_tokens=0)

    async def line(rid, text, card=None, answers=None):
        lines.append((text, card, answers))

    async def stopped(rid, message_ids):
        return message_ids == {"m1"}

    async def answer(rid, text):
        return {"kind": "continue", "instruction": text, "text": "On it."}

    monkeypatch.setattr(resources, "session_scope", _Scope)
    monkeypatch.setattr(resources.runs_repo, "get", run)
    monkeypatch.setattr(resources, "_post_assistant_line", line)
    monkeypatch.setattr(resources.steer, "reply_stopped", stopped)
    monkeypatch.setattr("redcell_core.engine.assistant.answer_run", answer)
    await resources._answer_chat(RUN, "dig deeper", message_id="m1")
    assert lines == [("Stopped.", {"type": "stopped"}, "m1")]
