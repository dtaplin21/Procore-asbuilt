"""Add rag_documents and inspection_discrepancies tables for cross-system RAG & Discrepancy Agent.

Revision ID: q3r4a5g6d7i8
Revises: p2r3o4c5o6r7
Create Date: 2026-12-11
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "q3r4a5g6d7i8"
down_revision: Union[str, Sequence[str], None] = "p2r3o4c5o6r7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _table_exists("rag_documents"):
        op.create_table(
            "rag_documents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "company_id",
                sa.Integer(),
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column("source_system", sa.String(length=32), nullable=False),
            sa.Column("entity_type", sa.String(length=48), nullable=False),
            sa.Column("entity_id", sa.String(length=160), nullable=False),
            sa.Column("title", sa.String(length=500), nullable=True),
            sa.Column("inspection_number", sa.String(length=120), nullable=True),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
            sa.Column("embedding_json", sa.JSON(), nullable=True),
            sa.Column("embedding_model", sa.String(length=80), nullable=True),
            sa.Column("content_hash", sa.String(length=64), nullable=True),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.UniqueConstraint(
                "company_id",
                "source_system",
                "entity_type",
                "entity_id",
                name="uq_rag_documents_company_source_entity",
            ),
        )
        op.create_index("ix_rag_documents_company_id", "rag_documents", ["company_id"])
        op.create_index("ix_rag_documents_project_id", "rag_documents", ["project_id"])
        op.create_index("ix_rag_documents_source_system", "rag_documents", ["source_system"])
        op.create_index("ix_rag_documents_entity_type", "rag_documents", ["entity_type"])
        op.create_index("ix_rag_documents_entity_id", "rag_documents", ["entity_id"])
        op.create_index(
            "ix_rag_documents_inspection_number", "rag_documents", ["inspection_number"]
        )

    if not _table_exists("inspection_discrepancies"):
        op.create_table(
            "inspection_discrepancies",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "company_id",
                sa.Integer(),
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "drawing_id",
                sa.Integer(),
                sa.ForeignKey("drawings.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "markup_id",
                sa.Integer(),
                sa.ForeignKey("drawing_markups.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "procore_account_inspection_id",
                sa.Integer(),
                sa.ForeignKey("procore_account_inspections.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("app_inspection_number", sa.String(length=120), nullable=True),
            sa.Column("discrepancy_type", sa.String(length=64), nullable=False),
            sa.Column(
                "severity", sa.String(length=16), nullable=False, server_default="medium"
            ),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("details", sa.Text(), nullable=False),
            sa.Column("asbuilt_status", sa.String(length=40), nullable=True),
            sa.Column("procore_status", sa.String(length=80), nullable=True),
            sa.Column("procore_url", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
            sa.Column(
                "detected_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
        )
        op.create_index(
            "ix_inspection_discrepancies_company_id",
            "inspection_discrepancies",
            ["company_id"],
        )
        op.create_index(
            "ix_inspection_discrepancies_project_id",
            "inspection_discrepancies",
            ["project_id"],
        )
        op.create_index(
            "ix_inspection_discrepancies_drawing_id",
            "inspection_discrepancies",
            ["drawing_id"],
        )
        op.create_index(
            "ix_inspection_discrepancies_markup_id",
            "inspection_discrepancies",
            ["markup_id"],
        )
        op.create_index(
            "ix_inspection_discrepancies_app_inspection_number",
            "inspection_discrepancies",
            ["app_inspection_number"],
        )
        op.create_index(
            "ix_inspection_discrepancies_discrepancy_type",
            "inspection_discrepancies",
            ["discrepancy_type"],
        )
        op.create_index(
            "ix_inspection_discrepancies_status",
            "inspection_discrepancies",
            ["status"],
        )


def downgrade() -> None:
    if _table_exists("inspection_discrepancies"):
        op.drop_table("inspection_discrepancies")
    if _table_exists("rag_documents"):
        op.drop_table("rag_documents")
