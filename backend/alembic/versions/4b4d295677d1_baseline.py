"""baseline

Revision ID: 4b4d295677d1
Revises: 
Create Date: 2026-02-17 14:49:23.005561

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text


def _has_table(name: str) -> bool:
    """Copied from bootstrap migration so this revision is safe to run on fresh/CI DBs that already have the table."""
    return inspect(op.get_bind()).has_table(name)


_JQ_PROJECT_FK = "job_queue_project_id_fkey"


# revision identifiers, used by Alembic.
revision = '4b4d295677d1'
down_revision = "b1o2o3t4s5t6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not _has_table("job_queue"):
        op.create_table(
            "job_queue",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("job_type", sa.String(), nullable=False),
            sa.Column("status", sa.String(), nullable=False, server_default="pending"),
            sa.Column("input_data", sa.JSON(), nullable=True),
            sa.Column("output_url", sa.String(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("error_code", sa.String(), nullable=True),
            sa.Column("error_details", sa.JSON(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(),
                nullable=False,
                server_default=text("now()"),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(),
                nullable=False,
                server_default=text("now()"),
                onupdate=text("now()"),
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="job_queue_user_id_fkey"),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="job_queue_company_id_fkey"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="job_queue_project_id_fkey"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_job_queue_error_code", "job_queue", ["error_code"], unique=False)
        op.create_index("ix_job_queue_status", "job_queue", ["status"], unique=False)
        op.create_index("ix_job_queue_job_type", "job_queue", ["job_type"], unique=False)
    else:
        # For DBs where job_queue already exists (CI after bootstrap, or legacy), ensure project_id column + FK is present.
        # This mirrors the original intent of the idempotency block but runs the check unconditionally.
        # Skip FK creation on SQLite (used in some tests); Postgres/CI is the target.
        bind = op.get_bind()
        columns = {column["name"] for column in inspect(bind).get_columns("job_queue")}
        if "project_id" not in columns:
            op.add_column("job_queue", sa.Column("project_id", sa.Integer(), nullable=False))
            if bind.dialect.name != "sqlite":
                op.create_foreign_key(
                    _JQ_PROJECT_FK,
                    "job_queue",
                    "projects",
                    ["project_id"],
                    ["id"],
                )
    # ### end Alembic commands ###


def downgrade() -> None:
    op.drop_index("ix_job_queue_job_type", table_name="job_queue")
    op.drop_index("ix_job_queue_status", table_name="job_queue")
    op.drop_index("ix_job_queue_error_code", table_name="job_queue")
    op.drop_table("job_queue")

