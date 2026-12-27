"""How full a conversation is, when to compact it, and how to cut it without breaking tool calls.

Everything here is pure: no database, no model calls."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from ..model_caps import caps
from ..schemas import ExecutionSettings
from .media import KEEP_MEDIA, MEDIA_KEY
from .pricing import estimate_cost

BYTES_PER_TOKEN = 3.5
MESSAGE_OVERHEAD = 4
MEDIA_TOKENS = 1500

UNKNOWN_WINDOW = 128_000
DEFAULT_REPLY_TOKENS = 8000
MAX_REPLY_TOKENS = 16000
TOOL_RESULT_ROOM = 8000
RESERVE_SHARE = 0.4

TAIL_SHARE = 0.2
TAIL_MAX_TOKENS = 24000
RATIO_MIN, RATIO_MAX = 0.5, 3.0

CLIP_ABOVE = 1200
CLIP_HEAD = 600
CLIP_TAIL = 300

FACTS_HEADER = "[REDCELL context] Where things stand, rebuilt from REDCELL's own records"
SUMMARY_HEADER = "[REDCELL context] Notes on the earlier conversation, which was compacted to save room"

_OPEN = re.compile(r"\[REDCELL:UNTRUSTED ([0-9a-f]+)\]")
_MARKER = re.compile(r"\[REDCELL:/?UNTRUSTED [^\]]*\](?:\n|\\n)?")
_MARKER_LINE = re.compile(r"\[REDCELL:/?UNTRUSTED [^\]]*\]\n?")
_FRAMED = re.compile(r"^(\[REDCELL:UNTRUSTED (?P<nonce>[0-9a-f]+)\]\n)(?P<body>.*)"
                     r"(\n\[REDCELL:/UNTRUSTED (?P=nonce)\])(?P<rest>.*)$", re.S)


def _text_tokens(text: str) -> int:
    return int(len(text.encode("utf-8", "replace")) / BYTES_PER_TOKEN) + 1 if text else 0


def message_tokens(message: dict[str, Any]) -> int:
    content = message.get("content")
    total = MESSAGE_OVERHEAD
    if isinstance(content, str):
        total += _text_tokens(content)
    elif isinstance(content, list):
        for part in content:
            is_text = isinstance(part, dict) and part.get("type") == "text"
            total += _text_tokens(str(part.get("text") or "")) if is_text else MEDIA_TOKENS
    if message.get("tool_calls"):
        total += _text_tokens(json.dumps(message["tool_calls"], default=str))
    return total


def estimate_tokens(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> int:
    """A rough prompt size for messages and tool definitions, used when no provider count is at hand."""
    media = sum(len(m.get(MEDIA_KEY) or []) for m in messages)
    total = sum(message_tokens(m) for m in messages) + min(media, KEEP_MEDIA) * MEDIA_TOKENS
    return total + (_text_tokens(json.dumps(tools, default=str)) if tools else 0)


def fill_usage(out: dict[str, Any], prompt_guess: int, model: tuple[str, str]) -> bool:
    """Complete the usage of one answer where the provider left counts out: from the total when that is
    enough, else by estimate. Returns whether the prompt size is an estimate."""
    total, prompt, reply = (int(out.get(k) or 0) for k in ("usage_tokens", "input_tokens", "output_tokens"))
    estimated = prompt <= 0
    said = {"content": out.get("content"), "tool_calls": out.get("tool_calls")}
    if not reply and (said["content"] or said["tool_calls"]):
        reply = total - prompt if 0 < prompt < total else message_tokens(said)
    if estimated:
        prompt = max(total - reply, 0) or prompt_guess
    if (prompt, reply) == (int(out.get("input_tokens") or 0), int(out.get("output_tokens") or 0)):
        return estimated
    out.update({"input_tokens": prompt, "output_tokens": reply, "usage_tokens": max(total, prompt + reply)})
    if not out.get("cost") and model[1]:
        out["cost"] = estimate_cost(model[1], prompt, reply, model[0])
    return estimated


@dataclass(frozen=True)
class ContextPolicy:
    window: int | None
    max_output: int | None = None
    percent: int = 80
    auto: bool = True

    @property
    def size(self) -> int:
        """The window to plan with: the model's own, or a common size when nobody knows it."""
        return self.window or UNKNOWN_WINDOW

    @property
    def reserve(self) -> int:
        """Room kept free for the reply and for one batch of tool results."""
        reply = min(self.max_output or DEFAULT_REPLY_TOKENS, MAX_REPLY_TOKENS)
        return int(min(reply + TOOL_RESULT_ROOM, self.size * RESERVE_SHARE))

    @property
    def trigger(self) -> int | None:
        """Prompt size at which the history is compacted, or None when it never is."""
        if not self.auto:
            return None
        return int(min(self.size * self.percent / 100, self.size - self.reserve))

    def tail_tokens(self, size: int, tight: bool = False) -> int:
        keep = min((self.window or size) * TAIL_SHARE, size * 0.4, TAIL_MAX_TOKENS)
        return int(keep / 2 if tight else keep)


def context_policy(provider: str, model: str, cfg: ExecutionSettings, window: int | None = None) -> ContextPolicy:
    known = caps(provider, model)
    return ContextPolicy(window=window or known.context, max_output=known.max_output,
                            percent=cfg.compact_at_percent, auto=cfg.auto_compact)


@dataclass
class AgentMeter:
    """What one agent used, and how its estimates compare with what its provider counts."""

    agent_id: str = ""
    name: str = "orchestrator"
    role: str = "root"
    spent: int = 0
    ratio: float = 1.0
    floor: int = 0
    warned: bool = False

    def scale(self, estimate: int) -> int:
        return int(estimate * self.ratio)

    def calibrate(self, actual: int, estimate: int) -> None:
        if actual > 0 and estimate > 0:
            self.ratio = max(RATIO_MIN, min(RATIO_MAX, actual / estimate))


_aside: ContextVar[bool] = ContextVar("redcell_side_call", default=False)


@contextmanager
def side_call():
    """Mark a call that is not part of the agent's conversation, so it does not count as its context."""
    token = _aside.set(True)
    try:
        yield
    finally:
        _aside.reset(token)


def is_side_call() -> bool:
    return _aside.get()


agent_meter: ContextVar[AgentMeter | None] = ContextVar("redcell_agent_meter", default=None)


def is_context_message(message: dict[str, Any]) -> bool:
    content = message.get("content")
    return isinstance(content, str) and content.startswith((FACTS_HEADER, SUMMARY_HEADER))


def split_head(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The opening messages (prompt, briefing, first instructions) and the conversation after them."""
    for i, m in enumerate(messages):
        if m.get("role") in ("assistant", "tool") or is_context_message(m):
            return messages[:i], messages[i:]
    return messages, []


def units(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group messages so that a tool call always travels with every one of its results."""
    out: list[list[dict[str, Any]]] = []
    waiting: set[str] = set()
    for m in messages:
        role = m.get("role")
        if out and (role == "tool" or (waiting and role != "assistant")):
            out[-1].append(m)
            waiting.discard(str(m.get("tool_call_id")))
            continue
        waiting = {str(c.get("id")) for c in m.get("tool_calls") or []} if role == "assistant" else set()
        out.append([m])
    return out


def split_tail(messages: list[dict[str, Any]], keep_tokens: int,
               ratio: float = 1.0) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Older messages and the recent tail. The tail always holds the last assistant turn and
    everything after it, then as many earlier turns as fit in `keep_tokens`."""
    groups = units(messages)
    fresh = next((i for i, g in enumerate(groups) if not is_context_message(g[0])), len(groups))
    last = max((i for i, g in enumerate(groups) if g[0].get("role") == "assistant"), default=fresh)
    start = last
    used = sum(message_tokens(m) for g in groups[last:] for m in g) * ratio
    for i in range(last - 1, -1, -1):
        if any(is_context_message(m) for m in groups[i]):
            break
        used += sum(message_tokens(m) for m in groups[i]) * ratio
        if used > keep_tokens:
            break
        start = i
    return [m for g in groups[:start] for m in g], [m for g in groups[start:] for m in g]


def _clip(text: str, head: int, tail: int) -> str:
    cut = len(text) - head - tail
    return f"{text[:head]}\n[... {cut} characters cut from this older output to save room ...]\n{text[-tail:]}"


def clip_tool_text(text: str, above: int = CLIP_ABOVE, head: int = CLIP_HEAD, tail: int = CLIP_TAIL) -> str:
    """Shorten one tool output. The markers around captured data stay in place."""
    if len(text) <= above:
        return text
    framed = _FRAMED.match(text)
    if framed is None:
        return _clip(text, head, tail)
    body = framed["body"]
    if len(body) > above:
        body = _clip(body, head, tail)
    return f"{framed[1]}{body}{framed[4]}{framed['rest'][:above]}"


def clip_tool_outputs(messages: list[dict[str, Any]], above: int = CLIP_ABOVE) -> list[dict[str, Any]]:
    out = []
    for m in messages:
        content = m.get("content")
        if m.get("role") == "tool" and isinstance(content, str):
            clipped = clip_tool_text(content, above, above // 2, above // 4)
            if clipped != content:
                m = {**m, "content": clipped}
        out.append(m)
    return out


def without_markers(text: str) -> str:
    return _MARKER.sub("", text)


def split_unread(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The history up to the last assistant turn, and that turn with the results no call has read yet."""
    last = max((i for i, m in enumerate(messages) if m.get("role") == "assistant"), default=len(messages))
    return messages[:last], messages[last:]


def marker_nonce(messages: list[dict[str, Any]]) -> str | None:
    """The token that the system prompt of this history declared for captured data."""
    for m in messages:
        if m.get("role") == "system" and (found := _OPEN.search(str(m.get("content") or ""))):
            return found[1]
    return None


def _short(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit * 2 // 3]} [... {len(text) - limit} characters cut ...] {text[-(limit // 3):]}"


def _transcript_lines(messages: list[dict[str, Any]], limit: int) -> list[str]:
    lines = []
    for m in messages:
        if is_context_message(m):
            continue
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        text = _MARKER_LINE.sub("", str(content or "")).strip()
        role = m.get("role")
        if role == "assistant":
            if text:
                lines.append(f"AGENT: {_short(text, limit)}")
            for call in m.get("tool_calls") or []:
                fn = call.get("function") or call
                lines.append(f"AGENT CALLED {fn.get('name')}: {_short(str(fn.get('arguments') or ''), limit)}")
        elif role == "tool":
            lines.append(f"RESULT of {m.get('name') or 'tool'}: {_short(text, limit)}")
        elif text:
            lines.append(f"INPUT: {_short(text, limit * 2)}")
    return lines


def render_transcript(messages: list[dict[str, Any]], max_chars: int) -> str:
    """The conversation as plain text for the summary call, shortened evenly before anything is left out."""
    lines: list[str] = []
    for limit in (2000, 900, 400, 160):
        lines = _transcript_lines(messages, limit)
        if sum(len(line) + 1 for line in lines) <= max_chars:
            return "\n".join(lines)
    room, kept = max_chars - 80, []
    for line in reversed(lines):
        if room < len(line) + 1:
            break
        room -= len(line) + 1
        kept.append(line)
    left_out = len(lines) - len(kept)
    return "\n".join([f"[the {left_out} oldest lines are left out here]", *reversed(kept)])


def previous_summary(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        content = m.get("content")
        if isinstance(content, str) and content.startswith(SUMMARY_HEADER):
            return without_markers(content.split("\n", 1)[1]).strip() if "\n" in content else ""
    return ""
