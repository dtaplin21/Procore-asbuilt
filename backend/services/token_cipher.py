"""Encrypt Procore tokens at rest using AES-256-GCM.

New tokens use the ``enc:v2:`` prefix (AES-256-GCM with a 96-bit random nonce).
Legacy Fernet tokens (``enc:``) and pre-encryption plaintext values still
decrypt so a deploy does not lock out existing connections.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from config import settings

_LEGACY_PREFIX = "enc:"
_V2_PREFIX = "enc:v2:"
_NONCE_BYTES = 12


def _key_bytes() -> bytes:
    return hashlib.sha256(settings.session_secret.encode("utf-8")).digest()


def _legacy_fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_key_bytes()))


def seal_token(value: str) -> str:
    if value.startswith(_V2_PREFIX):
        return value
    if value.startswith(_LEGACY_PREFIX):
        value = reveal_token(value)
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_key_bytes()).encrypt(nonce, value.encode("utf-8"), None)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"{_V2_PREFIX}{encoded}"


def reveal_token(value: str) -> str:
    if value.startswith(_V2_PREFIX):
        try:
            raw = base64.urlsafe_b64decode(value[len(_V2_PREFIX) :].encode("ascii"))
            if len(raw) <= _NONCE_BYTES:
                return value
            nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
            return AESGCM(_key_bytes()).decrypt(nonce, ciphertext, None).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            raise ValueError("Could not decrypt stored Procore token") from exc
    if value.startswith(_LEGACY_PREFIX):
        try:
            return _legacy_fernet().decrypt(value[len(_LEGACY_PREFIX) :].encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise ValueError("Could not decrypt stored Procore token") from exc
    return value
