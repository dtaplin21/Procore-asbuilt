"""First-party account signup, sign-in, and session identity."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from errors import BadRequest, Conflict, Unauthenticated
from models.models import Company, User, UserCompany, UserSettings
from services.passwords import hash_password, validate_password, verify_password

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SIGNIN_FAILED_MESSAGE = "Email or password is incorrect."


def normalize_email(email: str) -> str:
    if not isinstance(email, str):
        raise BadRequest("Enter a valid email address.")
    normalized = email.strip().lower()
    if not normalized or not _EMAIL_RE.match(normalized) or len(normalized) > 320:
        raise BadRequest("Enter a valid email address.")
    return normalized


def find_user_by_email(db: Session, email: str) -> User | None:
    normalized = normalize_email(email)
    return db.query(User).filter(func.lower(User.email) == normalized).first()


def session_payload_for_user(
    user: User, *, procore_user_id: str | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "uid": int(user.id),
        "sv": int(getattr(user, "session_version", 1) or 1),
    }
    if procore_user_id:
        payload["procore_user_id"] = str(procore_user_id)
    return payload


def companies_for_user(db: Session, user_id: int) -> list[dict[str, Any]]:
    rows = (
        db.query(UserCompany, Company)
        .join(Company, Company.id == UserCompany.company_id)
        .filter(UserCompany.user_id == user_id)
        .order_by(Company.name.asc())
        .all()
    )
    result: list[dict[str, Any]] = []
    for membership, company in rows:
        role = (membership.role or "").strip().lower()
        if role not in ("admin", "member"):
            role = ""
        result.append(
            {
                "id": int(company.id),
                "name": company.name,
                "role": role,
            }
        )
    return result


def signup_user(db: Session, email: str, password: str) -> User:
    normalized = normalize_email(email)
    validate_password(password)
    if find_user_by_email(db, normalized) is not None:
        raise Conflict("An account with this email already exists.")

    user = User(
        email=normalized,
        password_hash=hash_password(password),
        password_updated_at=datetime.now(timezone.utc),
        session_version=1,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("An account with this email already exists.") from exc

    company = Company(name=f"{normalized}'s company", procore_company_id=None)
    db.add(company)
    db.flush()
    db.add(
        UserCompany(
            user_id=int(user.id),
            company_id=int(company.id),
            role="admin",
        )
    )
    db.add(UserSettings(user_id=int(user.id)))
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User:
    try:
        normalized = normalize_email(email)
    except BadRequest:
        raise Unauthenticated(SIGNIN_FAILED_MESSAGE) from None
    user = db.query(User).filter(func.lower(User.email) == normalized).first()
    stored_hash = getattr(user, "password_hash", None) if user is not None else None
    if user is None or not stored_hash or not verify_password(password, stored_hash):
        raise Unauthenticated(SIGNIN_FAILED_MESSAGE)
    return user


def set_user_password(db: Session, user: User, password: str) -> None:
    validate_password(password)
    user.password_hash = hash_password(password)
    user.password_updated_at = datetime.now(timezone.utc)
    current = int(getattr(user, "session_version", 1) or 1)
    user.session_version = current + 1
    db.add(user)
    db.commit()
