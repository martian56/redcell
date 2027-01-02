"""Voice messages and reading aloud: the helper models the operator calls from the chat."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from redcell_core import attachments, helper_models
from redcell_core.engine import media
from redcell_core.logs import get_logger
from redcell_core.models import ChatMessage as ChatRow
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.schemas import TranscribeInput, Transcription
from redcell_core.security import current_user
from redcell_core.storage import storage
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db
from ..ratelimit import rate_limit

router = APIRouter(tags=["chat"], dependencies=[Depends(current_user)])

_log = get_logger("api.chat_media")
SPEAK_MAX_CHARS = 4000


async def _main(s: AsyncSession, run) -> tuple[str, str]:
    _, _, _, default = await helper_models.context(s)
    return (run.provider or default[0], run.model or default[1])


@router.post("/runs/{rid}/chat/transcribe", response_model=Transcription,
             dependencies=[Depends(rate_limit("transcribe", 30, 60))])
async def transcribe(rid: str, body: TranscribeInput, s: AsyncSession = Depends(db)) -> Transcription:
    """Turn a voice recording into the text of the operator's message, with the hear_audio helper.
    The cost is booked to the run."""
    run = await runs_repo.get(s, rid)
    if run is None:
        raise HTTPException(404, "run not found")
    row = await files_repo.get(s, body.file_id)
    if row is None or row.session_id != run.session_id:
        raise HTTPException(404, "recording not found")
    if attachments.kind_of(row.content_type, row.filename) != "audio":
        raise HTTPException(415, "Only audio can be transcribed.")
    resolution = await helper_models.resolve(s, "hear_audio", await _main(s, run))
    if not resolution.available:
        raise HTTPException(409, resolution.reason)
    data = await storage.get_bytes(row.bucket, row.object_key)
    try:
        out = await media.transcribe(resolution, data, row.content_type, row.filename)
    except Exception as exc:
        _log.warning("transcription failed for run %s: %s", rid, str(exc)[:300])
        raise HTTPException(502, f"{resolution.model} could not transcribe the recording. Try again.") from None
    if out.cost or out.tokens:
        await runs_repo.set_meters(s, rid, out.tokens, out.cost, 0)
    return Transcription(text=out.text, model=out.model, cost_usd=out.cost)


def _speakable(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[`*#>|]|(?<!\w)_+|_+(?!\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()[:SPEAK_MAX_CHARS]


@router.post("/chat/{mid}/speech", dependencies=[Depends(rate_limit("speak", 20, 60))])
async def speech(mid: str, s: AsyncSession = Depends(db)) -> Response:
    """Read an assistant message aloud with the speak helper. The cost is booked to its run."""
    row = await s.get(ChatRow, mid)
    if row is None or row.role != "assistant":
        raise HTTPException(404, "message not found")
    text = _speakable(row.text or "")
    if not text:
        raise HTTPException(422, "This message has no text to read aloud.")
    run = await runs_repo.get(s, row.run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    resolution = await helper_models.resolve(s, "speak", await _main(s, run))
    if not resolution.available:
        raise HTTPException(409, resolution.reason)
    try:
        audio, mime, cost = await media.speak(resolution, text)
    except Exception as exc:
        _log.warning("speech failed for message %s: %s", mid, str(exc)[:300])
        raise HTTPException(502, f"{resolution.model} could not read the message aloud. Try again.") from None
    if cost:
        await runs_repo.set_meters(s, row.run_id, 0, cost, 0)
    if mime not in attachments.AUDIO:
        mime = "audio/mpeg"
    return Response(content=audio, media_type=mime, headers={
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "no-store"})
