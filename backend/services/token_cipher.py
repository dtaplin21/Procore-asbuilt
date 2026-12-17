"""Encrypt Procore tokens before they are stored.

Existing plaintext values still decrypt: a value without the ``enc:`` prefix
is returned as-is so a deploy does not lock out current connections.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config import settings

_PREFIX = "enc:"


def _fernet() -> Fernet:
    raw = settings.session_secret.encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal_token(value: str) -> str:
    if value.startswith(_PREFIX):
        return value
    sealed = _fernet().encrypt(value.encode("utf-8")).decode("ascii")
    return f"{_PREFIX}{sealed}"


def reveal_token(value: str) -> str:
    if not value.startswith(_PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(_PREFIX) :].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return value
