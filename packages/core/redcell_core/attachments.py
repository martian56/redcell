"""Chat attachments: what a file is, how large it may be, and how it may be shown.

Only raster images and plain audio or video are ever served inline, and only after their bytes
were sniffed. Everything else, including SVG and HTML, is served as a download. Images captured
from targets go through the same checks as the operator's uploads.
"""

from __future__ import annotations

import codecs
import io
import mimetypes
import re

from .config import settings

RASTER = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
AUDIO = frozenset({"audio/wav", "audio/ogg", "audio/webm", "audio/mpeg", "audio/mp4", "audio/flac"})
VIDEO = frozenset({"video/mp4", "video/webm"})
INLINE = RASTER | AUDIO | VIDEO

TEXT_TYPES = frozenset({
    "text/plain", "text/csv", "text/markdown", "application/json", "application/x-yaml", "text/x-python",
    "application/x-sh", "text/x-log",
})
TEXT_SUFFIXES = (".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".log", ".py", ".sh", ".ini", ".conf",
                 ".cfg", ".toml", ".xml", ".html", ".htm", ".js", ".ts", ".go", ".rs", ".java", ".c", ".h",
                 ".php", ".rb", ".sql", ".env", ".nmap", ".gnmap", ".har", ".req", ".http")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

VIEW_MAX_BYTES = 25 * 1024 * 1024
THUMB_PX = 480
_MAX_PIXELS = 40_000_000


def sniff(head: bytes) -> str | None:
    """The type the bytes really are, for the types REDCELL renders or reads. None otherwise."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return None
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm" if b"webm" in head[:64] else "application/x-matroska"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        return "audio/mp4" if brand in (b"M4A ", b"M4B ") else "video/mp4"
    return None


def declared(filename: str, content_type: str | None) -> str:
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    if ct and ct != "application/octet-stream":
        return ct
    return (mimetypes.guess_type(filename)[0] or "application/octet-stream").lower()


def content_type_for(filename: str, content_type: str | None, head: bytes, *, voice: bool = False) -> str:
    """The type to store: the sniffed one when the bytes say so, else the declared one. A browser
    recording in webm or mp4 keeps its audio type when it came from the voice recorder."""
    real = sniff(head)
    claimed = declared(filename, content_type)
    if real in ("video/webm", "video/mp4") and (voice or claimed.startswith("audio/")):
        return "audio/webm" if real == "video/webm" else "audio/mp4"
    if real:
        return real
    if claimed in INLINE or claimed == "application/pdf":
        return "application/octet-stream"
    return claimed


def kind_of(content_type: str, filename: str = "") -> str:
    ct = (content_type or "").lower()
    if ct in RASTER:
        return "image"
    if ct.startswith("audio/"):
        return "audio"
    if ct.startswith("video/"):
        return "video"
    if ct.startswith("image/") and filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
        return "image"
    return "file"


def limit_bytes(kind: str) -> int:
    mb = {
        "image": settings.attachment_image_max_mb,
        "audio": settings.attachment_audio_max_mb,
        "video": settings.attachment_video_max_mb,
    }.get(kind, settings.attachment_file_max_mb)
    return int(float(mb) * 1024 * 1024)


def limit_text(kind: str) -> str:
    mb = limit_bytes(kind) / (1024 * 1024)
    noun = {"image": "Images", "audio": "Audio files", "video": "Videos"}.get(kind, "Files")
    return f"{noun} can be up to {mb:g} MB."


def inline_type(head: bytes) -> str | None:
    real = sniff(head)
    return real if real in INLINE else None


def is_text(content_type: str, filename: str) -> bool:
    ct = (content_type or "").lower()
    return ct.startswith("text/") or ct in TEXT_TYPES or filename.lower().endswith(TEXT_SUFFIXES)


def decode_text(data: bytes, limit: int = 20000) -> str | None:
    utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    if not utf16 and b"\x00" in data[:4096]:
        return None
    encoding = "utf-16" if utf16 else "utf-8"
    text = data.decode(encoding, errors="replace")
    if "\x00" in text[:4096]:
        return None
    bad = len(text) - len(data.decode(encoding, errors="ignore")) if "\ufffd" in text else 0
    if bad > max(16, len(text) // 50) or (utf16 and bad * 2 > len(text)):
        return None
    return text[:limit]


_XML_REFERENCE = re.compile(r"&(?:#x([0-9A-Fa-f]+)|#([0-9]+)|(amp|lt|gt|quot|apos));")
_XML_ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}


def _referenced_character(match: re.Match[str]) -> str:
    hexadecimal, decimal, name = match.groups()
    if name:
        return _XML_ENTITIES[name]
    digits = (hexadecimal or decimal).lstrip("0")
    code = int(digits or "0", 16 if hexadecimal else 10) if len(digits) <= 7 else 0
    allowed = code in (0x9, 0xA, 0xD) or 0x20 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF
    return chr(code) if allowed else "\ufffd"


def docx_text(data: bytes, limit: int = 20000) -> str | None:
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo("word/document.xml")
            if info.file_size > 20 * 1024 * 1024:
                return None
            xml = zf.read(info).decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
    # Runs of blank paragraphs are shortened; line breaks typed inside one are all kept.
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:(?:br|cr)\b[^>]*>", "\x0b", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = _XML_REFERENCE.sub(_referenced_character, re.sub(r"<[^>]+>", "", xml))
    text = re.sub(r"\n{3,}", "\n\n", text).replace("\x0b", "\n").strip()
    return text[:limit] or None


def thumbnail(data: bytes, size: int = THUMB_PX) -> tuple[bytes, str] | None:
    """A small re-encoded copy of a raster image, or None when the bytes are not one Pillow
    reads safely. Re-encoding also drops anything hidden in the original file."""
    if inline_type(data[:64]) not in RASTER:
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    Image.MAX_IMAGE_PIXELS = _MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.thumbnail((size, size))
            alpha = img.mode in ("RGBA", "LA", "P")
            out = io.BytesIO()
            if alpha:
                img.convert("RGBA").save(out, "PNG", optimize=True)
                return out.getvalue(), "image/png"
            img.convert("RGB").save(out, "JPEG", quality=82)
            return out.getvalue(), "image/jpeg"
    except Exception:
        return None


def ascii_name(raw: str) -> str:
    return raw.encode("ascii", "ignore").decode().replace('"', "").replace("\r", "").replace("\n", "") or "file"


def payload(row, **extra) -> dict:
    """The attachment as stored on a chat message, from its file row."""
    ct = row.content_type or "application/octet-stream"
    kind = kind_of(ct, row.filename)
    out = {"fileId": row.id, "filename": row.filename, "contentType": ct, "size": int(row.size or 0),
           "kind": kind, "inline": ct in INLINE}
    out.update({k: v for k, v in extra.items() if v not in (None, "", False)})
    return out


def get(att: dict, camel: str, snake: str, default=None):
    if camel in att:
        return att[camel]
    return att.get(snake, default)


async def for_message(s, session_id: str, items: list[dict] | None) -> list[dict]:
    """Rebuild the attachments a client sent from their file rows, so a client can only point at
    files of this session and cannot supply derived text of its own."""
    from .repositories import files as files_repo
    out: list[dict] = []
    for att in items or []:
        fid = str(get(att, "fileId", "file_id", "") or "")
        row = await files_repo.get(s, fid) if fid else None
        if row is None or row.session_id != session_id:
            raise ValueError(f"Unknown attachment: {fid or 'missing id'}")
        voice = bool(get(att, "voice", "voice", False)) and kind_of(row.content_type, row.filename) == "audio"
        duration = get(att, "durationMs", "duration_ms")
        transcript = get(att, "transcript", "transcript")
        by = get(att, "transcribedBy", "transcribed_by")
        out.append(payload(
            row, voice=voice,
            durationMs=max(0, min(int(duration), 3_600_000)) if isinstance(duration, (int, float)) else None,
            transcript=str(transcript)[:20000] if voice and transcript else None,
            transcribedBy=str(by)[:200] if voice and by else None,
        ))
    return out


SECOND_LEVEL = frozenset({"co", "com", "org", "net", "ac", "gov", "edu"})


def _origin(url: str) -> tuple[str, str, int | None] | None:
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    if not parts.scheme or not parts.hostname:
        return None
    scheme = parts.scheme.lower()
    return scheme, parts.hostname.lower(), port or {"http": 80, "https": 443}.get(scheme)


def _site(scheme: str, host: str) -> tuple[str, str]:
    import ipaddress
    try:
        ipaddress.ip_address(host)
        return scheme, host
    except ValueError:
        pass
    labels = host.split(".")
    keep = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL else 2
    return scheme, ".".join(labels[-keep:])


def resource_policy(own_origin: str, web_origins: list[str]) -> str:
    """The Cross-Origin-Resource-Policy for inline files: same-origin when the console is served
    from the API's origin, same-site when every configured console origin shares the API's site,
    cross-origin only when one of them is on another site."""
    own = _origin(own_origin)
    if own is None:
        return "same-origin"
    others = [o for o in (_origin(w) for w in web_origins) if o is not None and o != own]
    if not others:
        return "same-origin"
    if all(_site(o[0], o[1]) == _site(own[0], own[1]) for o in others):
        return "same-site"
    return "cross-origin"
