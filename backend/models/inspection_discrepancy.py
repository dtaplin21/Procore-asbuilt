"""Cross-system inspection discrepancies detected between Procore and Procore-Asbuilt."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class InspectionDiscrepancy(Base):
    """Discrepancy flagged by the Cross-System Discrepancy Agent."""

    __tablename__ = "inspection_discrepancies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    drawing_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drawings.id", ondelete="CASCADE"), nullable=True, index=True
    )
    markup_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drawing_markups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    procore_account_inspection_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("procore_account_inspections.id", ondelete="SET NULL"), nullable=True
    )
    app_inspection_number: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    discrepancy_type: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )  # status_mismatch | missing_asbuilt | unmatched_in_procore | notes_conflict
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")  # high | medium | low
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    asbuilt_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    procore_status: Mapped[str | None] = mapped_column(String(80), nullable=True)
    procore_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)  # open | resolved
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
