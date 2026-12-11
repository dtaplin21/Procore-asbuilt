"""Models for caching Procore account inspections and AI-matched Procore deep links."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProcoreAccountInspection(Base):
    """Snapshot of an inspection/checklist discovered in a connected Procore account."""

    __tablename__ = "procore_account_inspections"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "procore_project_id",
            "procore_inspection_id",
            name="uq_procore_account_inspections_company_project_insp",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    procore_project_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    procore_project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    procore_inspection_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    inspection_number: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str | None] = mapped_column(String(80), nullable=True)
    inspection_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    procore_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class InspectionProcoreLink(Base):
    """Connection between an app highlighted inspection markup and its matched Procore inspection."""

    __tablename__ = "inspection_procore_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    drawing_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drawings.id", ondelete="CASCADE"), nullable=True, index=True
    )
    markup_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drawing_markups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    app_inspection_number: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    procore_account_inspection_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("procore_account_inspections.id", ondelete="SET NULL"), nullable=True
    )
    procore_project_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    procore_inspection_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    procore_inspection_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    procore_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unmatched")
    match_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    match_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
