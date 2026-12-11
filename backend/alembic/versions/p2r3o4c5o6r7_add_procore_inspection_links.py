"""Add procore_account_inspections and inspection_procore_links tables.

Revision ID: p2r3o4c5o6r7
Revises: o1f2f3l4i5n6
Create Date: 2026-12-10
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "p2r3o4c5o6r7"
down_revision: Union[str, Sequence[str], None] = "o1f2f3l4i5n6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _table_exists("procore_account_inspections"):
        op.create_table(
            "procore_account_inspections",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "company_id",
                sa.Integer(),
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("procore_project_id", sa.String(length=80), nullable=False),
            sa.Column("procore_project_name", sa.String(length=255), nullable=True),
            sa.Column("procore_inspection_id", sa.String(length=80), nullable=False),
            sa.Column("inspection_number", sa.String(length=120), nullable=True),
            sa.Column("name", sa.String(length=500), nullable=True),
            sa.Column("status", sa.String(length=80), nullable=True),
            sa.Column("inspection_type", sa.String(length=120), nullable=True),
            sa.Column("procore_url", sa.Text(), nullable=True),
            sa.Column("raw_json", sa.JSON(), nullable=True),
            sa.Column(
                "synced_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.UniqueConstraint(
                "company_id",
                "procore_project_id",
                "procore_inspection_id",
                name="uq_procore_account_inspections_company_project_insp",
            ),
        )
        op.create_index(
            "ix_procore_account_inspections_company_id",
            "procore_account_inspections",
            ["company_id"],
        )
        op.create_index(
            "ix_procore_account_inspections_procore_project_id",
            "procore_account_inspections",
            ["procore_project_id"],
        )
        op.create_index(
            "ix_procore_account_inspections_procore_inspection_id",
            "procore_account_inspections",
            ["procore_inspection_id"],
        )
        op.create_index(
            "ix_procore_account_inspections_inspection_number",
            "procore_account_inspections",
            ["inspection_number"],
        )

    if not _table_exists("inspection_procore_links"):
        op.create_table(
            "inspection_procore_links",
            sa.Column("id", sa.Integer(), primary_key=True),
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
            sa.Column("app_inspection_number", sa.String(length=120), nullable=False),
            sa.Column(
                "procore_account_inspection_id",
                sa.Integer(),
                sa.ForeignKey("procore_account_inspections.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("procore_project_id", sa.String(length=80), nullable=True),
            sa.Column("procore_inspection_id", sa.String(length=80), nullable=True),
            sa.Column("procore_inspection_name", sa.String(length=500), nullable=True),
            sa.Column("procore_url", sa.Text(), nullable=True),
            sa.Column(
                "match_status",
                sa.String(length=32),
                nullable=False,
                server_default="unmatched",
            ),
            sa.Column("match_confidence", sa.Float(), nullable=True),
            sa.Column("match_method", sa.String(length=40), nullable=True),
            sa.Column("match_reason", sa.Text(), nullable=True),
            sa.Column(
                "last_synced_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.Column(
                "created_at",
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
            "ix_inspection_procore_links_project_id",
            "inspection_procore_links",
            ["project_id"],
        )
        op.create_index(
            "ix_inspection_procore_links_drawing_id",
            "inspection_procore_links",
            ["drawing_id"],
        )
        op.create_index(
            "ix_inspection_procore_links_markup_id",
            "inspection_procore_links",
            ["markup_id"],
        )
        op.create_index(
            "ix_inspection_procore_links_app_inspection_number",
            "inspection_procore_links",
            ["app_inspection_number"],
        )


def downgrade() -> None:
    if _table_exists("inspection_procore_links"):
        op.drop_table("inspection_procore_links")
    if _table_exists("procore_account_inspections"):
        op.drop_table("procore_account_inspections")
