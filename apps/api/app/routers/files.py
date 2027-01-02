"""File storage."""

from __future__ import annotations

from collections.abc import AsyncIterator
from urllib.parse import quote

from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from redcell_core import attachments
from redcell_core.config import settings
from redcell_core.repositories import files as files_repo
from redcell_core.repositories import ids
from redcell_core.schemas import ChatAttachment, FileMeta
from redcell_core.security import current_user
from redcell_core.storage import is_missing, safe_filename, storage
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import db, require_session

router = APIRouter(tags=["files"], dependencies=[Depends(current_user)])

_LOCKED = "default-src 'none'; sandbox"
_GONE = "This file is no longer in storage."


def _disposition(kind: str, raw: str) -> str:
    return f"{kind}; filename=\"{attachments.ascii_name(raw)}\"; filename*=UTF-8''{quote(raw)}"


@router.post("/sessions/{sid}/files", response_model=FileMeta)
async def upload(sid: str, file: UploadFile, kind: str = Form("upload"),
                 s: AsyncSession = Depends(db)) -> FileMeta:
    if not safe_filename(file.filename):
        raise HTTPException(400, "invalid filename")
    await require_session(s, sid)
    data = await _read_capped(file, int(settings.upload_max_mb * 1024 * 1024))
    if data is None:
        raise HTTPException(413, f"{file.filename} is too large. Files can be up to {settings.upload_max_mb:g} MB.")
    key = f"{sid}/{ids.new_id('f')}/{file.filename}"
    content_type = file.content_type or "application/octet-stream"
    await storage.put(settings.bucket_uploads, key, data, content_type)
    row = await files_repo.create(s, {
        "session_id": sid, "bucket": settings.bucket_uploads, "object_key": key,
        "filename": file.filename, "kind": kind or "upload", "content_type": content_type,
        "size": len(data), "visibility": "private", "source": "operator",
    })
    return FileMeta.model_validate(row)


async def _read_capped(file: UploadFile, cap: int) -> bytes | None:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1 << 20)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > cap:
            return None
        chunks.append(chunk)


@router.post("/sessions/{sid}/attachments", response_model=ChatAttachment)
async def upload_attachment(sid: str, file: UploadFile, voice: bool = Form(False),
                            s: AsyncSession = Depends(db)) -> ChatAttachment:
    """A file attached to a chat message. Its size is checked against the limit for its kind and
    its type is taken from its bytes, not from what the browser claimed."""
    name = (file.filename or "").strip()
    if not safe_filename(name) or len(name) > 200:
        raise HTTPException(400, "That file name cannot be stored. Rename the file and try again.")
    await require_session(s, sid)
    claimed = "audio" if voice else attachments.kind_of(attachments.declared(name, file.content_type), name)
    biggest = max(attachments.limit_bytes(k) for k in ("image", "file", "audio", "video"))
    data = await _read_capped(file, biggest)
    if data is None:
        raise HTTPException(413, f"{name} is too large. {attachments.limit_text(claimed)}")
    if not data:
        raise HTTPException(400, f"{name} is empty.")
    content_type = attachments.content_type_for(name, file.content_type, data[:64], voice=voice)
    kind = attachments.kind_of(content_type, name)
    if voice and kind != "audio":
        raise HTTPException(415, "The recording is not an audio file REDCELL can use. Try again.")
    if len(data) > attachments.limit_bytes(kind):
        raise HTTPException(413, f"{name} is too large. {attachments.limit_text(kind)}")
    key = f"{sid}/chat/{ids.new_id('f')}/{name}"
    await storage.put(settings.bucket_uploads, key, data, content_type)
    row = await files_repo.create(s, {
        "session_id": sid, "bucket": settings.bucket_uploads, "object_key": key, "filename": name,
        "kind": "voice" if voice else "chat", "content_type": content_type, "size": len(data),
        "visibility": "private", "source": "operator",
    })
    return ChatAttachment.model_validate(attachments.payload(row, voice=voice))


@router.get("/sessions/{sid}/files", response_model=list[FileMeta])
async def list_files(sid: str, kind: str | None = Query(None),
                     s: AsyncSession = Depends(db)) -> list[FileMeta]:
    await require_session(s, sid)
    return [FileMeta.model_validate(f) for f in await files_repo.list_for_session(s, sid, kind=kind)]


@router.get("/sessions/{sid}/findings/{fid}/files", response_model=list[FileMeta])
async def list_finding_files(sid: str, fid: str, s: AsyncSession = Depends(db)) -> list[FileMeta]:
    await require_session(s, sid)
    return [FileMeta.model_validate(f) for f in await files_repo.list_for_finding(s, sid, fid)]


async def _open(bucket: str, key: str) -> AsyncIterator[bytes]:
    """The content of a stored file, read once before the response starts so a missing one is a 404."""
    chunks = storage.stream_get(bucket, key)
    try:
        first = await anext(chunks, b"")
    except ClientError as exc:
        if is_missing(exc):
            raise HTTPException(404, _GONE) from None
        raise

    async def content() -> AsyncIterator[bytes]:
        yield first
        async for chunk in chunks:
            yield chunk

    return content()


@router.get("/files/{fid}")
async def download(fid: str, s: AsyncSession = Depends(db)):
    row = await files_repo.get(s, fid)
    if row is None:
        raise HTTPException(404, "file not found")
    ct = row.content_type or "application/octet-stream"
    if not (ct in attachments.INLINE or ct == "application/pdf" or ct in attachments.TEXT_TYPES):
        ct = "application/octet-stream"
    return StreamingResponse(
        await _open(row.bucket, row.object_key),
        media_type=ct,
        headers={
            "Content-Disposition": _disposition("attachment", row.filename or fid),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": _LOCKED,
            "Cache-Control": "no-store",
        },
    )


async def _inline_bytes(s: AsyncSession, fid: str):
    row = await files_repo.get(s, fid)
    if row is None:
        raise HTTPException(404, "file not found")
    if int(row.size or 0) > attachments.VIEW_MAX_BYTES:
        raise HTTPException(413, "This file is too large to show here. Download it instead.")
    try:
        data = await storage.get_bytes(row.bucket, row.object_key)
    except ClientError as exc:
        if is_missing(exc):
            raise HTTPException(404, _GONE) from None
        raise
    if len(data) > attachments.VIEW_MAX_BYTES:
        raise HTTPException(413, "This file is too large to show here. Download it instead.")
    real = attachments.inline_type(data[:64])
    if real is None:
        raise HTTPException(415, "This file cannot be shown here. Download it instead.")
    if real.startswith("video/") and (row.content_type or "").startswith("audio/"):
        real = row.content_type
    return row, data, real


def own_origin(request: Request) -> str:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc)
    return f"{proto}://{host.split(',')[0].strip()}"


def _inline(request: Request, data: bytes, media_type: str, filename: str) -> Response:
    return Response(content=data, media_type=media_type, headers={
        "Content-Disposition": _disposition("inline", filename),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": _LOCKED,
        "Cross-Origin-Resource-Policy": attachments.resource_policy(own_origin(request), settings.origins),
        "Cache-Control": "private, max-age=3600",
    })


@router.get("/files/{fid}/view")
async def view(fid: str, request: Request, s: AsyncSession = Depends(db)) -> Response:
    """A raster image, audio or video file for the chat to show. Served only after its bytes
    were sniffed as one of those types; anything else is refused and must be downloaded."""
    row, data, real = await _inline_bytes(s, fid)
    return _inline(request, data, real, row.filename or fid)


@router.get("/files/{fid}/thumb")
async def thumb(fid: str, request: Request, s: AsyncSession = Depends(db)) -> Response:
    row = await files_repo.get(s, fid)
    if row is None:
        raise HTTPException(404, "file not found")
    key = f"thumbs/{fid}"
    try:
        cached = await storage.get_bytes(settings.bucket_uploads, key)
        real = attachments.inline_type(cached[:64])
        if real in attachments.RASTER:
            return _inline(request, cached, real, row.filename or fid)
    except Exception:
        pass
    row, data, real = await _inline_bytes(s, fid)
    if real not in attachments.RASTER:
        raise HTTPException(415, "Only images have a preview.")
    made = attachments.thumbnail(data)
    if made is None:
        return _inline(request, data, real, row.filename or fid)
    small, small_type = made
    try:
        await storage.put(settings.bucket_uploads, key, small, small_type)
    except Exception:
        pass
    return _inline(request, small, small_type, row.filename or fid)


@router.delete("/files/{fid}", status_code=204)
async def remove(fid: str, s: AsyncSession = Depends(db)) -> None:
    row = await files_repo.get(s, fid)
    if row is None:
        raise HTTPException(404, "file not found")
    await storage.delete(row.bucket, row.object_key)
    try:
        await storage.delete(settings.bucket_uploads, f"thumbs/{fid}")
    except Exception:
        pass
    await files_repo.delete(s, fid)
