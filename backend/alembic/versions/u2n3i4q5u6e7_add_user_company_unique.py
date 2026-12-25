"""Require one membership row per user and company.

Revision ID: u2n3i4q5u6e7
Revises: t1u2v3w4x5y6
"""

from __future__ import annotations

from alembic import op

revision = "u2n3i4q5u6e7"
down_revision = "t1u2v3w4x5y6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM user_companies
        WHERE id NOT IN (
            SELECT MIN(id) FROM user_companies GROUP BY user_id, company_id
        )
        """
    )
    op.create_unique_constraint(
        "uq_user_companies_user_company",
        "user_companies",
        ["user_id", "company_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_user_companies_user_company",
        "user_companies",
        type_="unique",
    )
