"""Add first-party password columns and constrain membership roles.

Revision ID: a9u8t7h6p5w4
Revises: u2n3i4q5u6e7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a9u8t7h6p5w4"
down_revision = "u2n3i4q5u6e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            """
            SELECT lower(email) AS normalized, COUNT(*) AS matches
            FROM users
            GROUP BY lower(email)
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()
    if duplicates:
        details = ", ".join(str(row[0]) for row in duplicates)
        raise RuntimeError(
            "Cannot add account passwords while mixed-case duplicate emails exist: "
            + details
        )

    op.add_column("users", sa.Column("password_hash", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("password_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "session_version",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
    )

    op.execute(
        """
        UPDATE user_companies
        SET role = 'member'
        WHERE role IS NULL OR role NOT IN ('admin', 'member')
        """
    )
    op.alter_column(
        "user_companies",
        "role",
        existing_type=sa.String(),
        nullable=False,
        server_default="member",
    )
    op.create_check_constraint(
        "ck_user_companies_role",
        "user_companies",
        "role IN ('admin', 'member')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_user_companies_role", "user_companies", type_="check")
    op.alter_column(
        "user_companies",
        "role",
        existing_type=sa.String(),
        nullable=True,
        server_default=None,
    )
    op.drop_column("users", "session_version")
    op.drop_column("users", "password_updated_at")
    op.drop_column("users", "password_hash")
