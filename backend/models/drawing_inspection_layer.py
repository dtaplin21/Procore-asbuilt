"""Drawing-page highlight buckets keyed by project, drawing, and catalog type.

One layer is the live highlight set for a single inspection type on one drawing
in one project. Pipeline ``inspection_runs`` stay many-per-drawing and are not
the uniqueness key for these buckets.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

DRAWING_INSPECTION_TYPES: tuple[str, ...] = (
    "Civil",
    "Structural",
    "Architectural",
    "Fire Protection",
    "Mechanical Dry",
    "Electrical",
    "Mechanical Wet",
    "Plumbing",
    "Med Gas",
    "Drywall",
    "Suspended Ceiling",
    "Firestopping",
)

_CATALOG_SQL = ", ".join(f"'{name}'" for name in DRAWING_INSPECTION_TYPES)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DrawingInspectionLayer(Base):
    __tablename__ = "drawing_inspection_layers"
    __table_args__ = (
        CheckConstraint(
            f"inspection_type IN ({_CATALOG_SQL})",
            name="ck_drawing_inspection_layers_inspection_type",
        ),
        UniqueConstraint(
            "project_id",
            "drawing_id",
            "inspection_type",
            name="uq_drawing_inspection_layers_project_drawing_type",
        ),
        UniqueConstraint(
            "id",
            "drawing_id",
            name="uq_drawing_inspection_layers_id_drawing",
        ),
        UniqueConstraint(
            "id",
            "drawing_id",
            "inspection_type",
            name="uq_drawing_inspection_layers_id_drawing_type",
        ),
        ForeignKeyConstraint(
            ["drawing_id", "project_id"],
            ["drawings.id", "drawings.project_id"],
            ondelete="CASCADE",
            name="fk_drawing_inspection_layers_drawing_project",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    drawing_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drawings.id", ondelete="CASCADE"), nullable=False
    )
    inspection_type: Mapped[str] = mapped_column(String(80), nullable=False)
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
