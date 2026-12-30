from __future__ import annotations

import datetime as dt
import unicodedata

NAME_WORDS = 6
NAME_CHARS = 48
_ZWJ = "\u200d"


def _continues(ch: str) -> bool:
    return ch == _ZWJ or unicodedata.category(ch).startswith("M") or 0x1F3FB <= ord(ch) <= 0x1F3FF


def _flag_half(ch: str) -> bool:
    return 0x1F1E6 <= ord(ch) <= 0x1F1FF


def _cut(text: str, limit: int) -> str:
    end = limit
    while end > 0 and (_continues(text[end]) or text[end - 1] == _ZWJ):
        end -= 1
    halves = 0
    while halves < end and _flag_half(text[end - 1 - halves]):
        halves += 1
    if halves % 2 and _flag_half(text[end]):
        end -= 1
    return text[:end]


def default_run_name(text: str | None, number: int, on: dt.date | None = None) -> str:
    words = unicodedata.normalize("NFC", text or "").split()
    short = " ".join(words[:NAME_WORDS])
    cut = len(words) > NAME_WORDS
    if len(short) > NAME_CHARS:
        cut = True
        head = short[:NAME_CHARS]
        short = head.rsplit(" ", 1)[0] if " " in head and short[NAME_CHARS] != " " else _cut(short, NAME_CHARS)
    short = short.rstrip(" .,:;")
    if not short:
        day = on or dt.datetime.now(dt.UTC).date()
        return f"Run {number}, {day:%b} {day.day}"
    return short + "..." if cut else short
