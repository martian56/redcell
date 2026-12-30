from __future__ import annotations

from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..crypto import decrypt, encrypt
from ..models import ProviderCredential
from . import ids


class UnreadableCredentialError(InvalidToken):
    def __init__(self, provider_id: str) -> None:
        self.provider_id = provider_id
        super().__init__(f"the saved key for {provider_id} can no longer be read, enter it again in Settings")


def _can_decrypt(ciphertext: str | None) -> bool:
    if not ciphertext:
        return False
    try:
        decrypt(ciphertext)
    except InvalidToken:
        return False
    return True


def status_of(row: ProviderCredential) -> dict[str, Any]:
    has_raw = bool(row.api_key_enc)
    readable = _can_decrypt(row.api_key_enc)
    return {
        "provider_id": row.provider_id,
        "has_key": readable,
        "unreadable": has_raw and not readable,
        "api_base": row.api_base,
    }


async def set_key(s: AsyncSession, provider_id: str, api_key: str, api_base: str | None = None) -> ProviderCredential:
    row = await s.get(ProviderCredential, provider_id)
    if row is None:
        row = ProviderCredential(provider_id=provider_id, created_at=ids.now_iso())
        s.add(row)
    if api_key:  # empty key means "leave existing key untouched"
        row.api_key_enc = encrypt(api_key)
    row.api_base = api_base or None
    await s.flush()
    return row


async def delete(s: AsyncSession, provider_id: str) -> bool:
    row = await s.get(ProviderCredential, provider_id)
    if not row:
        return False
    await s.delete(row)
    await s.flush()
    return True


async def get_api_base(s: AsyncSession, provider_id: str) -> str | None:
    row = await s.get(ProviderCredential, provider_id)
    return row.api_base if row else None


async def get_secret(s: AsyncSession, provider_id: str) -> tuple[str, str | None]:
    """Return (api_key, api_base) decrypted, or ('', None) if none stored."""
    row = await s.get(ProviderCredential, provider_id)
    if not row:
        return "", None
    try:
        return decrypt(row.api_key_enc), row.api_base
    except InvalidToken as exc:
        raise UnreadableCredentialError(provider_id) from exc


async def keyed_ids(s: AsyncSession) -> set[str]:
    rows = list((await s.scalars(select(ProviderCredential).where(ProviderCredential.api_key_enc != ""))).all())
    return {r.provider_id for r in rows if _can_decrypt(r.api_key_enc)}


async def list_status(s: AsyncSession) -> list[dict]:
    rows = list((await s.scalars(select(ProviderCredential))).all())
    return [status_of(r) for r in rows]
