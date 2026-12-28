"""Signatures for operator input that reaches the engine through Redis. The API signs each message with a
key derived from REDCELL_SECRET_KEY, and the engine ignores a message whose signature does not verify."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from .config import settings

_FIELD = "auth"
_CLOCK_SLACK = 30.0


def _digest(channel: str, payload: dict[str, Any], at: float, nonce: str) -> str:
    key = hmac.digest(settings.secret_key.encode(), b"redcell operator message v1", hashlib.sha256)
    body = json.dumps([channel, at, nonce, payload], sort_keys=True, separators=(",", ":"))
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def signed(channel: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The payload with a signature that is valid only for this channel or key, which names the run."""
    at, nonce = time.time(), secrets.token_hex(8)
    return {**payload, _FIELD: {"at": at, "nonce": nonce, "sig": _digest(channel, payload, at, nonce)}}


def nonce_if_valid(channel: str, message: Any, *, since: float | None = None) -> str | None:
    """The nonce of a correctly signed message, or None. With `since`, an older message is refused."""
    auth = message.get(_FIELD) if isinstance(message, dict) else None
    if not isinstance(auth, dict):
        return None
    at, nonce, sig = auth.get("at"), auth.get("nonce"), auth.get("sig")
    if not (isinstance(at, float) and isinstance(nonce, str) and isinstance(sig, str)):
        return None
    payload = {k: v for k, v in message.items() if k != _FIELD}
    if not hmac.compare_digest(sig.encode(), _digest(channel, payload, at, nonce).encode()):
        return None
    if since is not None and at < since - _CLOCK_SLACK:
        return None
    return nonce
