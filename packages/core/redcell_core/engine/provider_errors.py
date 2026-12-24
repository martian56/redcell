"""Turn a model provider error into a short reason a person can read, without leaking keys."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

PERMISSION = "permission refused"
AUTH = "authentication failed"
RATE_LIMITED = "rate limited"
UNAVAILABLE = "provider unavailable"
OTHER = "other"

RAW_LIMIT = 300
_REASON_LIMIT = 300
_SCAN_LIMIT = 20000
_MAX_DEPTH = 6
_MAX_NESTING = 64

_HEADLINES = {
    PERMISSION: "the model provider refused the request",
    AUTH: "the model provider did not accept the API key",
    RATE_LIMITED: "the model provider rate limited the request",
    UNAVAILABLE: "the model provider was unavailable",
    OTHER: "the model provider returned an error",
}

_ADVICE = {
    PERMISSION: "Check the provider account or pick another model, then Resume.",
    AUTH: "Check the provider API key or pick another model, then Resume.",
    RATE_LIMITED: "Wait a few minutes or pick another model, then Resume.",
    UNAVAILABLE: "Try again in a few minutes or pick another model, then Resume.",
    OTHER: "Check the provider account or pick another model, then Resume.",
}

_MARKERS = (
    (PERMISSION, ("user_blocked", "permission_error", "permissiondenied", "permission denied",
                  "forbidden", "access has been restricted")),
    (AUTH, ("authenticationerror", "authentication_error", "invalid_api_key", "invalid api key",
            "incorrect api key", "unauthorized", "no auth credentials", "invalid x-api-key")),
    (RATE_LIMITED, ("ratelimiterror", "rate limit", "rate_limit", "too many requests")),
    (UNAVAILABLE, ("serviceunavailable", "internalservererror", "apiconnectionerror", "overloaded",
                   "bad gateway", "service unavailable", "timed out", "timeout")),
)

_OVERFLOW_MARKERS = (
    "context_length_exceeded", "contextwindowexceeded", "context window exceeded", "maximum context length",
    "exceeds the context window", "exceed context limit", "exceeds the model's context", "context limit exceeded",
    "prompt is too long", "input is too long", "input token count", "too many input tokens",
    "reduce the length of the messages", "maximum prompt length", "exceeds the available context size",
)
_WINDOW_RES = (
    re.compile(r"maximum context length (?:is|of) ([\d,]{4,})", re.I),
    re.compile(r"tokens? > ([\d,]{4,}) maximum", re.I),
    re.compile(r"maximum number of (?:input )?tokens(?: allowed)? \(?([\d,]{4,})", re.I),
    re.compile(r"context (?:window|limit|size)[^\d]{0,20}([\d,]{4,})", re.I),
)

_GENERIC = {"", "error", "provider returned error", "unknown error", "an error occurred"}
_MESSAGE_KEYS = ("message", "detail", "error_description", "msg", "error")
_PROVIDER_MODULES = ("litellm", "openai", "anthropic", "httpx")

_BEARER_RE = re.compile(r"(?i)\bbearer\s+(?!\[redacted\])[A-Za-z0-9._~+/=\-]+")
_KEYVAL_RE = re.compile(
    r"(?i)((?:authorization|x-api-key|api[_-]?key|access[_-]?token|secret[_-]?key)"
    r"\\*[\"']?\s*[:=]\s*\\*[\"']?)(?!bearer\b)(?!\[redacted\])[^\s\"'\\,;}&]+"
)
_TOKEN_RES = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),
)
_CODE_RES = (
    re.compile(r"[\"']code[\"']\s*:\s*[\"']?(\d{3})\b"),
    re.compile(r"[\"']status(?:_code)?[\"']\s*:\s*[\"']?(\d{3})\b"),
    re.compile(r"(?i)\b(?:error code|status code|status|http)\s*[:=]?\s*(\d{3})\b"),
)
_PROVIDER_RE = re.compile(r"[\"']provider_name[\"']\s*:\s*[\"']([^\"'\\]{1,80})")
_MESSAGE_RE = re.compile(r"[\"'](?:message|detail|error_description)[\"']\s*:\s*\"((?:[^\"\\]|\\.)*)\"")
_MESSAGE_SQ_RE = re.compile(r"'(?:message|detail|error_description)'\s*:\s*'((?:[^'\\]|\\.)*)'")
_PREFIX_RE = re.compile(r"^(?:\s*(?:litellm\.)?[A-Za-z_]*(?:Error|Exception)\s*(?:[:\-]\s*|$))+")
_ERROR_CODE_RE = re.compile(r"^(?:Error code:\s*\d{3}\s*-\s*)")


def is_context_overflow(exc: BaseException) -> bool:
    """True when a provider refused a call because the conversation no longer fits its context."""
    if "contextwindowexceeded" in type(exc).__name__.lower():
        return True
    text = str(exc)[:_SCAN_LIMIT].lower()
    if any(marker in text for marker in ("rate limit", "rate_limit", "tokens per min", "too many requests")):
        return False
    return any(marker in text for marker in _OVERFLOW_MARKERS)


def reported_window(exc: BaseException) -> int | None:
    """The context size a provider named when it refused a call for length."""
    text = str(exc)[:_SCAN_LIMIT]
    for pattern in _WINDOW_RES:
        if (found := pattern.search(text)) and (size := int(found[1].replace(",", "") or 0)) >= 1000:
            return size
    return None


def _escaped_forms(secret: str) -> set[str]:
    forms = {secret}
    layer = {secret}
    for _ in range(3):
        layer = {f for v in layer for f in (json.dumps(v)[1:-1], json.dumps(v)[1:-1].replace("/", "\\/"))}
        forms |= layer
    return forms


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    forms: set[str] = set()
    for secret in secrets or ():
        if isinstance(secret, str) and len(secret) >= 6:
            forms |= _escaped_forms(secret)
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, "[redacted]")
    text = _BEARER_RE.sub("Bearer [redacted]", text)
    text = _KEYVAL_RE.sub(r"\1[redacted]", text)
    for pattern in _TOKEN_RES:
        text = pattern.sub("[redacted]", text)
    return text


def _trim(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _unescape_levels(text: str) -> list[str]:
    levels = [text]
    for _ in range(3):
        nxt = levels[-1].replace("\\\\", "\x00").replace('\\"', '"').replace("\x00", "\\")
        if nxt == levels[-1]:
            break
        levels.append(nxt)
    return levels


def _loads(value: str) -> Any:
    value = value.strip()
    if not value or value[0] not in "{[":
        return None
    try:
        return json.loads(value)
    except (ValueError, RecursionError):
        return None


def _objects(text: str) -> list[Any]:
    decoder = json.JSONDecoder()
    found: list[Any] = []
    index = text.find("{")
    tries = 0
    while index != -1 and len(found) < 8 and tries < 200:
        tries += 1
        try:
            obj, end = decoder.raw_decode(text, index)
        except (ValueError, RecursionError):
            index = text.find("{", index + 1)
            continue
        found.append(obj)
        index = text.find("{", end)
    return found


def _walk(node: Any, depth: int, out: list[tuple[int, str, Any]], nesting: int = 0) -> None:
    if depth > _MAX_DEPTH or nesting > _MAX_NESTING:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                nested = _loads(value)
                if nested is not None:
                    _walk(nested, depth + 1, out, nesting + 1)
                    continue
            if isinstance(value, (dict, list)):
                _walk(value, depth, out, nesting + 1)
            else:
                out.append((depth, str(key).lower(), value))
    elif isinstance(node, list):
        for item in node[:20]:
            _walk(item, depth, out, nesting + 1)


def _pick_message(candidates: list[tuple[int, str]]) -> str:
    useful = [(d, m) for d, m in candidates if m.strip().lower().rstrip(".") not in _GENERIC]
    if not useful:
        return ""
    best = max(d for d, _ in useful)
    return next(m for d, m in useful if d == best)


def _message(text: str, objects: list[Any]) -> str:
    fields: list[tuple[int, str, Any]] = []
    for obj in objects:
        _walk(obj, 0, fields)
    found = _pick_message([(d, v) for d, k, v in fields if k in _MESSAGE_KEYS and isinstance(v, str)])
    if found:
        return found
    candidates: list[tuple[int, str]] = []
    for level, layer in enumerate(_unescape_levels(text)):
        for match in _MESSAGE_RE.finditer(layer):
            candidates.append((level, _json_unquote(match.group(1))))
        for match in _MESSAGE_SQ_RE.finditer(layer):
            candidates.append((level, match.group(1).replace("\\'", "'")))
    found = _pick_message(candidates)
    if found:
        return found
    plain = _ERROR_CODE_RE.sub("", _PREFIX_RE.sub("", text.strip())).strip()
    head = plain.split("{", 1)[0].strip(" -:")
    return head or plain


def _json_unquote(value: str) -> str:
    try:
        return json.loads(f'"{value}"')
    except ValueError:
        return value.replace('\\"', '"')


def _codes(text: str, exc: Any) -> list[int]:
    codes: list[int] = []
    status = _status(exc)
    if status is not None:
        codes.append(status)
    for layer in _unescape_levels(text):
        for pattern in _CODE_RES:
            for match in pattern.finditer(layer):
                code = int(match.group(1))
                if 100 <= code <= 599 and code not in codes:
                    codes.append(code)
    return codes


def _provider(text: str) -> str | None:
    for layer in _unescape_levels(text):
        match = _PROVIDER_RE.search(layer)
        if match:
            return match.group(1).strip() or None
    return None


def _class_names(exc: Any) -> str:
    if not isinstance(exc, BaseException):
        return ""
    return " ".join(cls.__name__ for cls in type(exc).__mro__).lower()


def _kind(haystack: str, codes: list[int], status: int | None = None) -> tuple[str, int | None]:
    if status == 429:
        return RATE_LIMITED, status
    by_code = {PERMISSION: (403,), AUTH: (401,), RATE_LIMITED: (429,)}
    for kind, markers in _MARKERS:
        wanted = by_code.get(kind, ())
        code = next((c for c in codes if c in wanted or (kind == UNAVAILABLE and c >= 500)), None)
        if code is not None or any(m in haystack for m in markers):
            return kind, code if code is not None else (codes[0] if codes else None)
    return OTHER, codes[0] if codes else None


def _from_provider(exc: Any, text: str, provider: str | None) -> bool:
    if isinstance(exc, BaseException):
        for cls in type(exc).__mro__:
            if str(getattr(cls, "__module__", "")).split(".")[0] in _PROVIDER_MODULES:
                return True
    lowered = text.lower()
    return "litellm" in lowered or provider is not None


def _as_text(exc: Any) -> str:
    if exc is None:
        return ""
    if isinstance(exc, str):
        return exc
    if isinstance(exc, (bytes, bytearray)):
        return bytes(exc).decode("utf-8", "replace")
    if isinstance(exc, (dict, list)):
        try:
            return json.dumps(exc)
        except (TypeError, ValueError):
            pass
    try:
        return str(exc)
    except Exception:
        return type(exc).__name__


@dataclass(frozen=True)
class ProviderError:
    kind: str
    reason: str
    code: int | None
    provider: str | None
    raw: str
    from_provider: bool

    @property
    def fatal(self) -> bool:
        return self.kind in (PERMISSION, AUTH)

    @property
    def headline(self) -> str:
        return _HEADLINES.get(self.kind, _HEADLINES[OTHER])

    def _detail(self, with_kind: bool) -> str:
        parts = []
        if with_kind and self.kind != OTHER:
            parts.append(self.kind)
        if self.provider:
            parts.append(self.provider)
        if self.code is not None:
            parts.append(f"HTTP {self.code}")
        return f" ({', '.join(parts)})" if parts else ""

    @staticmethod
    def _sentence(text: str) -> str:
        return text if text.endswith((".", "!", "?")) else text + "."

    def summary(self) -> str:
        head = self.headline[0].upper() + self.headline[1:]
        return f"{head}: {self.reason}" if self.reason else head

    def activity_line(self) -> str:
        line = f"engine error: {self.headline}{self._detail(with_kind=True)}."
        if self.reason:
            line += f" {self._sentence(self.reason)}"
        if self.raw:
            line += f" Raw error: {_trim(self.raw, RAW_LIMIT)}"
        return line

    def chat_message(self) -> str:
        text = f"The run stopped because {self.headline}{self._detail(with_kind=False)}."
        if self.reason:
            text += f" The provider said: {self._sentence(self.reason)}"
        return f"{text} {_ADVICE.get(self.kind, _ADVICE[OTHER])}"


def describe_provider_error(exc: Any, secrets: Iterable[str] = ()) -> ProviderError:
    try:
        return _describe(exc, secrets)
    except Exception:
        return _fallback(exc)


def _fallback(exc: Any) -> ProviderError:
    status = _status(exc)
    kind = {401: AUTH, 403: PERMISSION, 429: RATE_LIMITED}.get(status or 0, OTHER)
    try:
        from_provider = _from_provider(exc, "", None)
    except Exception:
        from_provider = False
    return ProviderError(kind=kind, reason="", code=status, provider=None, raw="", from_provider=from_provider)


def _status(exc: Any) -> int | None:
    try:
        status = getattr(exc, "status_code", None)
    except Exception:
        return None
    return status if type(status) is int and 100 <= status <= 599 else None


def _describe(exc: Any, secrets: Iterable[str]) -> ProviderError:
    text = redact(_as_text(exc)[:_SCAN_LIMIT], list(secrets or ()))
    objects = _objects(text)
    reason = redact(_trim(_message(text, objects), _REASON_LIMIT), list(secrets or ()))
    codes = _codes(text, exc)
    provider = _provider(text)
    haystack = " ".join(layer.lower() for layer in _unescape_levels(text)) + " " + _class_names(exc)
    kind, code = _kind(haystack, codes, _status(exc))
    return ProviderError(kind=kind, reason=reason, code=code, provider=provider, raw=text,
                         from_provider=_from_provider(exc, text, provider))


def is_fatal_provider_error(exc: Any) -> bool:
    return describe_provider_error(exc).fatal
