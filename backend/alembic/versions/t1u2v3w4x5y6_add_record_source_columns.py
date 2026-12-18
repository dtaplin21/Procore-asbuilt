"""Record whether a finding or inspection result came from a model.

Revision ID: t1u2v3w4x5y6
Revises: s1d2e3f4f5e6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "t1u2v3w4x5y6"
down_revision = "s1d2e3f4f5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "findings",
        sa.Column("source", sa.String(), nullable=False, server_default="human"),
    )
    op.add_column("findings", sa.Column("accepted_at", sa.DateTime(), nullable=True))
    op.add_column(
        "inspection_results",
        sa.Column("source", sa.String(), nullable=False, server_default="human"),
    )


def downgrade() -> None:
    op.drop_column("inspection_results", "source")
    op.drop_column("findings", "accepted_at")
    op.drop_column("findings", "source")
