"""add sync_status to procore_connections

Revision ID: s1d2e3f4f5e6
Revises: j1o2b3e4r5r6
Create Date: 2026-12-15

"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "s1d2e3f4f5e6"
down_revision = "j1o2b3e4r5r6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "procore_connections",
        sa.Column("sync_status", sa.String(), nullable=True),
    )
    op.add_column(
        "procore_connections",
        sa.Column("sync_error_message", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("procore_connections", "sync_error_message")
    op.drop_column("procore_connections", "sync_status")
