"""Contract-drawing markups. Coordinates are display-frame fractions in [0, 1], y = 0 at the top.

Online desk CRUD (mutable). Offline field sync uses append-only ``inspection_markup_events``
instead — see ``models.offline_sync`` and Notes/architectural-impact/offline-field-sync-decisions.md.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base
from .drawing_inspection_layer import DrawingInspectionLayer  # noqa: F401


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DrawingMarkup(Base):
    __tablename__ = "drawing_markups"
    __table_args__ = (
        # Transitional highlight scope:
        # - non-highlights have neither a layer nor a run
        # - live highlights belong to a type layer, or remain unmapped legacy
        #   rows attached to a run
        # - soft-deleted highlights may lose both layer and run
        CheckConstraint(
            "("
            " ("
            "   is_inspection_highlight IS FALSE"
            "   AND inspection_layer_id IS NULL"
            "   AND inspection_run_id IS NULL"
            " )"
            " OR ("
            "   is_inspection_highlight IS TRUE"
            "   AND deleted_at IS NULL"
            "   AND ("
            "     inspection_layer_id IS NOT NULL"
            "     OR ("
            "       inspection_layer_id IS NULL"
            "       AND inspection_run_id IS NOT NULL"
            "     )"
            "   )"
            " )"
            " OR ("
            "   is_inspection_highlight IS TRUE"
            "   AND deleted_at IS NOT NULL"
            " )"
            ")",
            name="ck_drawing_markups_highlight_scope",
        ),
        ForeignKeyConstraint(
            ["inspection_run_id"],
            ["inspection_runs.id"],
            ondelete="RESTRICT",
            name="fk_drawing_markups_inspection_run_id",
        ),
        ForeignKeyConstraint(
            ["inspection_run_id", "drawing_id"],
            ["inspection_runs.id", "inspection_runs.master_drawing_id"],
            ondelete="RESTRICT",
            name="fk_drawing_markups_inspection_run_drawing",
        ),
        ForeignKeyConstraint(
            ["inspection_layer_id", "drawing_id"],
            ["drawing_inspection_layers.id", "drawing_inspection_layers.drawing_id"],
            ondelete="RESTRICT",
            name="fk_drawing_markups_inspection_layer_drawing",
        ),
        Index(
            "ix_drawing_markups_drawing_id_inspection_run_id_live",
            "drawing_id",
            "inspection_run_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_drawing_markups_inspection_run_id",
            "inspection_run_id",
            postgresql_where=text("inspection_run_id IS NOT NULL"),
        ),
        Index(
            "ix_drawing_markups_drawing_id_inspection_layer_id_live",
            "drawing_id",
            "inspection_layer_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_drawing_markups_inspection_layer_id",
            "inspection_layer_id",
            postgresql_where=text("inspection_layer_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drawing_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drawings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # polyline | cloud | arrow | rect | text
    points_json: Mapped[list[list[float]]] = mapped_column(JSON, nullable=False)  # [[x, y], ...] fractions
    label: Mapped[str | None] = mapped_column(Text, nullable=True)
    inspection_type: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    color: Mapped[str | None] = mapped_column(String(9), nullable=True)  # #RRGGBB or #RRGGBBAA
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    inspection_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    inspection_layer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_inspection_highlight: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
