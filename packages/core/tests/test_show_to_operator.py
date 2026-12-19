"""The agent shows the operator screenshots, saved files and container files in the chat, and
operator attachments are read for the main model with the helper cost booked to the run."""

import pytest
from redcell_core.bus import chat_channel
from redcell_core.config import settings
from redcell_core.db import session_scope
from redcell_core.engine import media
from redcell_core.engine.runner import LiveRunner
from redcell_core.engine.tools import EXECUTOR_TOOLS, ORCHESTRATOR_TOOLS
from redcell_core.repositories import chat as chat_repo
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import loot as loot_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.storage import storage

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class _Bus:
    def __init__(self):
        self.published = []

    async def publish_json(self, channel, payload):
        self.published.append((channel, payload))


class _Backend:
    def __init__(self, files=None):
        self.files = dict(files or {})
        self.staged = {}

    async def read_file(self, path):
        return self.files.get(path)

    async def stage_file(self, path, data):
        self.staged[path] = data


async def _runner(backend=None):
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "Show", "client": "QA", "scope": ["t.local"],
                                             "targets": ["http://t.local"], "status": "active"})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "model": "deepseek-v4-pro", "provider": "deepseek"})
    r = LiveRunner(_Bus(), run.id)
    r.session_id = ses.id
    r.backend = backend
    return r


def test_the_tool_is_offered_to_orchestrator_and_executors():
    names = {t["function"]["name"] for t in ORCHESTRATOR_TOOLS}
    assert "show_to_operator" in names
    assert "show_to_operator" in {t["function"]["name"] for t in EXECUTOR_TOOLS}


@pytest.mark.asyncio
async def test_shows_a_browser_screenshot_by_its_artifact_key():
    await storage.ensure_buckets()
    r = await _runner()
    key = f"browser/{r.run_id}/shot-1.png"
    await storage.put(settings.bucket_loot, key, PNG, "image/png")
    async with session_scope() as s:
        await loot_repo.create(s, {"session_id": r.session_id, "kind": "file",
                                   "label": "browser screenshot", "value": key, "source": "browser"})
    out = await r._show_to_operator({"items": [key], "caption": "The login page"})
    assert out["shown"] is True and out["files"] == ["shot-1.png"] and "in your report" in out["note"]
    async with session_scope() as s:
        rows = await chat_repo.list_for_run(s, r.run_id)
    assert rows[-1].role == "assistant" and rows[-1].text == "The login page"
    att = rows[-1].attachments[0]
    assert att["kind"] == "image" and att["inline"] is True and att["contentType"] == "image/png"
    chat = [p for c, p in r.bus.published if c == chat_channel(r.run_id)]
    assert chat[-1]["attachments"][0]["fileId"] == att["fileId"]
    again = await r._show_to_operator({"items": [key], "caption": "Here is the screenshot"})
    assert again["shown"] is False and again["already_shown"] == ["shot-1.png"]
    assert "Do not show them again" in again["note"]
    async with session_scope() as s:
        assert len(await files_repo.list_for_session(s, r.session_id, kind="screenshot")) == 1
        rows = await chat_repo.list_for_run(s, r.run_id)
    assert [m.text for m in rows if m.attachments] == ["The login page"]


@pytest.mark.asyncio
async def test_refuses_a_capture_of_another_session():
    await storage.ensure_buckets()
    r = await _runner()
    out = await r._show_to_operator({"items": ["browser/other-run/shot.png"]})
    assert out["shown"] is False and "not a capture of this session" in out["errors"][0]


@pytest.mark.asyncio
async def test_shows_a_container_file_after_saving_it():
    await storage.ensure_buckets()
    r = await _runner(_Backend({"/root/loot/page.html": b"<script>alert(1)</script>"}))
    out = await r._show_to_operator({"items": ["/root/loot/page.html"], "caption": "Found this"})
    assert out["shown"] is True
    async with session_scope() as s:
        rows = await chat_repo.list_for_run(s, r.run_id)
    att = rows[-1].attachments[0]
    assert att["kind"] == "file" and att["inline"] is False


@pytest.mark.asyncio
async def test_a_png_name_on_html_bytes_is_not_an_image():
    await storage.ensure_buckets()
    r = await _runner(_Backend({"/tmp/fake.png": b"<svg onload=alert(1)>"}))
    out = await r._show_to_operator({"items": ["/tmp/fake.png"]})
    assert out["shown"] is True
    async with session_scope() as s:
        rows = await chat_repo.list_for_run(s, r.run_id)
    att = rows[-1].attachments[0]
    assert att["kind"] == "file" and att["inline"] is False and att["contentType"] == "application/octet-stream"


@pytest.mark.asyncio
async def test_nothing_found_is_an_error_not_a_message():
    r = await _runner()
    out = await r._show_to_operator({"items": ["nope"]})
    assert out["shown"] is False and not [c for c, _ in r.bus.published if c == chat_channel(r.run_id)]


@pytest.mark.asyncio
async def test_operator_attachments_are_read_staged_and_booked(monkeypatch):
    await storage.ensure_buckets()
    r = await _runner(_Backend())

    class _Llm:
        class cfg:
            provider, model = "deepseek", "deepseek-v4-pro"

    r.llm = _Llm()
    async with session_scope() as s:
        row = await files_repo.create(s, {"session_id": r.session_id, "bucket": settings.bucket_uploads,
                                          "object_key": f"{r.session_id}/chat/x/login.png", "filename": "login.png",
                                          "kind": "chat", "content_type": "image/png", "size": len(PNG)})
        msg = await chat_repo.create(s, r.run_id, "operator", "what is this?", attachments=[
            {"fileId": row.id, "filename": "login.png", "contentType": "image/png", "size": len(PNG),
             "kind": "image"}])
    await storage.put(settings.bucket_uploads, f"{r.session_id}/chat/x/login.png", PNG, "image/png")

    async def fake_prepare(atts, **kw):
        out = media.Prepared(lines=["[Helper reading]"], cost=0.01, tokens=100)
        out.updates[0] = {"derivedText": "a login form", "derivedBy": "google/gemini-3.6-flash"}
        return out

    monkeypatch.setattr(media, "prepare", fake_prepare)
    prepared = await r._read_operator_attachments(msg.attachments, msg.id)
    assert prepared.lines == ["[Helper reading]"]
    assert r.backend.staged == {"/root/assessment/login.png": PNG}
    async with session_scope() as s:
        run = await runs_repo.get(s, r.run_id)
        saved = await s.get(type(msg), msg.id)
    assert float(run.cost_usd) == pytest.approx(0.01) and run.tokens == 100
    assert saved.attachments[0]["derivedText"] == "a login form"
    assert r.bus.published[-1][1]["attachments"][0]["derivedBy"] == "google/gemini-3.6-flash"


@pytest.mark.asyncio
async def test_executor_and_orchestrator_showing_the_same_file_post_it_once():
    import asyncio
    await storage.ensure_buckets()
    r = await _runner(_Backend({"/root/a.txt": b"a", "/root/b.txt": b"b"}))
    first = await r._show_to_operator({"items": ["/root/a.txt"], "caption": "From the executor"})
    async with session_scope() as s:
        fid = (await files_repo.find_artifact(s, r.session_id, "a.txt")).id
    relay, mixed = await asyncio.gather(
        r._show_to_operator({"items": [fid], "caption": "Relayed by the orchestrator"}),
        r._show_to_operator({"items": [fid, "/root/b.txt"], "caption": "Both"}),
    )
    assert first["shown"] is True and relay["shown"] is False and relay["already_shown"] == ["a.txt"]
    assert mixed["shown"] is True and mixed["files"] == ["b.txt"] and mixed["already_shown"] == ["a.txt"]
    async with session_scope() as s:
        rows = await chat_repo.list_for_run(s, r.run_id)
    names = [a["filename"] for m in rows for a in (m.attachments or [])]
    assert sorted(names) == ["a.txt", "b.txt"]
