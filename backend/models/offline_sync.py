"""Offline field sync: devices, append-only markup events, sync conflicts.

Hardened with DB-level CHECK constraints, partial indexes, server_seq cursor,
raw_event preservation, and Postgres append-only triggers (see migration o1f2f3l4i5n6).
Adapted to Procore-asbuilt's Integer PKs (users, projects, drawings).

See Notes/architectural-impact/offline-field-sync-decisions.md.
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

_JSONB = JSON().with_variant(JSONB(), "postgresql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _in(col: str, enum_cls: type[enum.Enum]) -> str:
    vals = ", ".join(f"'{m.value}'" for m in enum_cls)
    return f"{col} IN ({vals})"


class DeviceStatus(str, enum.Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    LOST = "lost"


class MarkupEventKind(str, enum.Enum):
    CREATE = "create"
    AMEND = "amend"
    VOID = "void"


class ApplyStatus(str, enum.Enum):
    APPLIED = "applied"
    STALE_REVISION = "stale_revision"
    REJECTED = "rejected"


class ConflictKind(str, enum.Enum):
    STALE_REVISION = "stale_revision"
    UNKNOWN_TARGET = "unknown_target"
    AUTH_EXPIRED = "auth_expired"
    DEVICE_REVOKED = "device_revoked"
    VALIDATION_FAILED = "validation_failed"
    DIVERGENT_DUPLICATE = "divergent_duplicate"


class ConflictStatus(str, enum.Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class ConflictResolution(str, enum.Enum):
    REAPPLIED_TO_NEW_REVISION = "reapplied_to_new_revision"
    DISCARDED = "discarded"
    MANUALLY_MERGED = "manually_merged"


class RegisteredDevice(Base):
    """High-priority device registry for audit-grade provenance. Revoke instead of deleting."""

    __tablename__ = "registered_devices"
    __table_args__ = (
        CheckConstraint(_in("status", DeviceStatus), name="ck_registered_devices_status_valid"),
        UniqueConstraint("device_key", name="uq_registered_devices_device_key"),
        Index("ix_registered_devices_user_id", "user_id"),
        Index(
            "ix_registered_devices_inactive",
            "id",
            postgresql_where=text("status <> 'active'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Stable client-generated installation id; survives logins, resets on reinstall.
    device_key: Mapped[str] = mapped_column(String(128), nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    os_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=DeviceStatus.ACTIVE.value,
        server_default=DeviceStatus.ACTIVE.value,
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    # Throttle writes in the service layer (e.g. at most once / 10 min).
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )

    markup_events: Mapped[list["InspectionMarkupEvent"]] = relationship(
        back_populates="device", lazy="raise"
    )


class InspectionMarkupEvent(Base):
    """Append-only markup event (create / amend / void).

    Immutability is enforced by Postgres triggers (forbid_mutation). Current state of a
    markup = fold of its events ordered by server_seq. apply_status is set once at insert.
    """

    __tablename__ = "inspection_markup_events"
    __table_args__ = (
        CheckConstraint(
            _in("event_kind", MarkupEventKind), name="ck_inspection_markup_events_event_kind_valid"
        ),
        CheckConstraint(
            _in("apply_status", ApplyStatus), name="ck_inspection_markup_events_apply_status_valid"
        ),
        CheckConstraint(
            "(event_kind = 'create' AND target_event_id IS NULL) OR "
            "(event_kind IN ('amend', 'void') AND target_event_id IS NOT NULL)",
            name="ck_inspection_markup_events_target_matches_kind",
        ),
        CheckConstraint(
            "(event_kind = 'void' AND payload_json IS NULL) OR "
            "(event_kind <> 'void' AND payload_json IS NOT NULL)",
            name="ck_inspection_markup_events_payload_matches_kind",
        ),
        UniqueConstraint(
            "device_id", "client_event_id", name="uq_inspection_markup_events_device_client_event"
        ),
        UniqueConstraint("server_seq", name="uq_inspection_markup_events_server_seq"),
        Index("ix_inspection_markup_events_drawing_seq", "drawing_id", "server_seq"),
        Index("ix_inspection_markup_events_project_id", "project_id"),
        Index("ix_inspection_markup_events_markup_entity_id", "markup_entity_id"),
        Index(
            "ix_inspection_markup_events_target_event_id",
            "target_event_id",
            postgresql_where=text("target_event_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Monotonic server-assigned cursor for sync pulls (clients pull with small overlap).
    server_seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)

    client_event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    device_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("registered_devices.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False
    )
    drawing_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drawings.id", ondelete="RESTRICT"), nullable=False
    )
    # Optional inspection-run scope for highlight events. Nullable so historical
    # append-only rows remain valid; backfill may populate it when unambiguous.
    inspection_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Optional drawing-page type-layer scope. Nullable so historical append-only
    # rows remain valid; backfill copies it from a mapped markup when possible.
    inspection_layer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Snapshot token captured at download (e.g. indexed_at ISO or content hash).
    drawing_revision_token: Mapped[str] = mapped_column(String(128), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    event_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    apply_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ApplyStatus.APPLIED.value,
        server_default=ApplyStatus.APPLIED.value,
    )
    markup_entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Root create event id; required for amend/void, NULL for create.
    target_event_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("inspection_markup_events.id", ondelete="RESTRICT"), nullable=True
    )

    payload_schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(_JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    device: Mapped[RegisteredDevice] = relationship(back_populates="markup_events", lazy="raise")


class SyncConflict(Base):
    """Review queue for sync events that could not be applied cleanly.

    Not a merge table: nothing is overwritten. Original client payload is preserved in raw_event.
    """

    __tablename__ = "sync_conflicts"
    __table_args__ = (
        CheckConstraint(
            _in("conflict_kind", ConflictKind), name="ck_sync_conflicts_conflict_kind_valid"
        ),
        CheckConstraint(_in("status", ConflictStatus), name="ck_sync_conflicts_status_valid"),
        CheckConstraint(
            f"resolution IS NULL OR {_in('resolution', ConflictResolution)}",
            name="ck_sync_conflicts_resolution_valid",
        ),
        CheckConstraint(
            "(status = 'open' AND resolved_at IS NULL) OR "
            "(status <> 'open' AND resolved_at IS NOT NULL AND resolved_by_user_id IS NOT NULL)",
            name="ck_sync_conflicts_resolution_audit_complete",
        ),
        UniqueConstraint(
            "device_id",
            "client_event_id",
            "conflict_kind",
            name="uq_sync_conflicts_device_event_kind",
        ),
        Index(
            "ix_sync_conflicts_open",
            "drawing_id",
            "created_at",
            postgresql_where=text("status = 'open'"),
        ),
        Index(
            "ix_sync_conflicts_markup_event_id",
            "markup_event_id",
            postgresql_where=text("markup_event_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="RESTRICT"), nullable=True
    )
    drawing_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drawings.id", ondelete="RESTRICT"), nullable=True
    )
    device_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("registered_devices.id", ondelete="RESTRICT"), nullable=True
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    # Null when rejected before a markup event row could be stored (e.g. auth failure).
    markup_event_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("inspection_markup_events.id", ondelete="RESTRICT"), nullable=True
    )
    client_event_id: Mapped[str] = mapped_column(String(64), nullable=False)

    conflict_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ConflictStatus.OPEN.value,
        server_default=ConflictStatus.OPEN.value,
    )
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(_JSONB, nullable=True)
    detail_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_event: Mapped[dict[str, Any]] = mapped_column(_JSONB, nullable=False)

    resolution: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolved_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )
