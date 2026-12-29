"""Password hashing and policy for first-party accounts.

Uses the bcrypt library directly. passlib 1.7.4 cannot load bcrypt 5 in this
environment, so this module never imports passlib.
"""

from __future__ import annotations

import bcrypt

from errors import BadRequest

MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_BYTES = 72


def validate_password(password: str) -> None:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_CHARS:
        raise BadRequest("Password must be at least 8 characters.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise BadRequest("Password is too long.")


def hash_password(password: str) -> str:
    validate_password(password)
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("ascii")


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash or not isinstance(password, str):
        return False
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"),
            password_hash.encode("ascii"),
        )
    except (ValueError, TypeError):
        return False
