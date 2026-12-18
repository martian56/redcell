from __future__ import annotations

from .code import CODE
from .descriptor import Kind
from .general import GENERAL
from .mobile import MOBILE
from .network import NETWORK
from .osint import OSINT

DEFAULT_KIND = "general"

KINDS: dict[str, Kind] = {kind.id: kind for kind in (GENERAL, NETWORK, OSINT, CODE, MOBILE)}


def get_kind(kind_id: str | None) -> Kind:
    kind = KINDS.get((kind_id or "").strip().lower())
    if kind is None or not kind.available:
        return KINDS[DEFAULT_KIND]
    return kind
