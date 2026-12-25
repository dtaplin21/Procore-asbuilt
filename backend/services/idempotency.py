import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, cast

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from errors import AppError, BadRequest
from models.models import IdempotencyKey

DEFAULT_TTL_MINUTES = 60


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def lock_has_expired(status: str | None, locked_until: datetime | None, now: datetime | None = None) -> bool:
    """An in-progress key can be retried once its lease is over.

    A missing lease is treated as expired so a crash cannot pin the key forever.
    """
    if status != "in_progress":
        return False
    current = _as_utc(now or datetime.now(timezone.utc))
    locked = _as_utc(locked_until)
    if current is None:
        return False
    if locked is None:
        return True
    return locked <= current


def stable_request_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def reject_failed_replay(status: str | None) -> None:
    """A failed attempt must not be returned as a successful response."""
    if status == "failed":
        from errors import Conflict

        raise Conflict(
            "The previous attempt failed. Retry with a new Idempotency-Key."
        )


def begin_idempotent_operation(
    db: Session,
    *,
    scope: str,
    idempotency_key: str,
    request_payload: dict[str, Any],
    ttl_minutes: int = DEFAULT_TTL_MINUTES,
) -> tuple[IdempotencyKey, bool]:
    req_hash = stable_request_hash(request_payload)
    now = datetime.now(timezone.utc)
    lock_until = now + timedelta(minutes=ttl_minutes)

    existing = (
        db.query(IdempotencyKey)
        .filter(
            IdempotencyKey.scope == scope,
            IdempotencyKey.idempotency_key == idempotency_key,
        )
        .first()
    )

    if existing is not None:
        if cast(str, existing.request_hash) != req_hash:
            raise BadRequest("Idempotency-Key was reused with a different request payload")
        if lock_has_expired(cast(str | None, existing.status), cast(datetime | None, existing.locked_until), now):
            existing.status = "in_progress"  # type: ignore[assignment]
            existing.locked_until = lock_until  # type: ignore[assignment]
            existing.response_payload = None  # type: ignore[assignment]
            db.commit()
            db.refresh(existing)
            return existing, True
        return existing, False

    row = IdempotencyKey(
        scope=scope,
        idempotency_key=idempotency_key,
        request_hash=req_hash,
        status="in_progress",
        locked_until=lock_until,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        row = (
            db.query(IdempotencyKey)
            .filter(
                IdempotencyKey.scope == scope,
                IdempotencyKey.idempotency_key == idempotency_key,
            )
            .first()
        )
        if row is None:
            raise AppError("Idempotency race: row missing after IntegrityError")
        if cast(str, row.request_hash) != req_hash:
            raise BadRequest("Idempotency-Key was reused with a different request payload")
        return row, False

    db.refresh(row)
    return row, True


def finish_idempotent_operation(
    db: Session,
    *,
    row_id: int,
    response_payload: dict[str, Any],
    resource_reference: Optional[dict[str, Any]] = None,
) -> IdempotencyKey:
    row = db.query(IdempotencyKey).filter(IdempotencyKey.id == row_id).first()
    if row is None:
        raise AppError(f"Idempotency row not found: {row_id}")
    row.status = "completed"  # type: ignore[assignment]
    row.response_payload = response_payload  # type: ignore[assignment]
    row.resource_reference = resource_reference  # type: ignore[assignment]
    row.locked_until = None  # type: ignore[assignment]
    db.commit()
    db.refresh(row)
    return row


def fail_idempotent_operation(
    db: Session,
    *,
    row_id: int,
    response_payload: dict[str, Any],
) -> IdempotencyKey:
    row = db.query(IdempotencyKey).filter(IdempotencyKey.id == row_id).first()
    if row is None:
        raise AppError(f"Idempotency row not found: {row_id}")
    row.status = "failed"  # type: ignore[assignment]
    row.response_payload = response_payload  # type: ignore[assignment]
    row.locked_until = None  # type: ignore[assignment]
    db.commit()
    db.refresh(row)
    return row
