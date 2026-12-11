"""Unified Cross-System RAG document store covering both Procore and Procore-Asbuilt."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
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


class RagDocument(Base):
    """Indexed document chunk with embedding vector for cross-system hybrid retrieval."""

    __tablename__ = "rag_documents"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "source_system",
            "entity_type",
            "entity_id",
            name="uq_rag_documents_company_source_entity",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source_system: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # procore | asbuilt
    entity_type: Mapped[str] = mapped_column(
        String(48), nullable=False, index=True
    )  # procore_inspection | procore_attachment | asbuilt_highlight | asbuilt_drawing
    entity_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    inspection_number: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    embedding_json: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
