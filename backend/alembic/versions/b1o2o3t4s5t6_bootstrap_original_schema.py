"""Create the original tables that later revisions only alter.

Revision ID: b1o2o3t4s5t6
Revises:
Create Date: 2026-12-30

The historical baseline assumes ``users``, ``companies``, ``projects``,
``job_queue``, ``user_companies``, and ``procore_connections`` already exist.
Those tables were originally created by application startup, not by Alembic.
A fresh database (CI) therefore fails on the baseline. This revision creates
the pre-migration shape of those tables, and the two original tables no later
revision creates. Each table is skipped when it already exists, so a database
that was created by ``init_db()`` or by an earlier Alembic run is unchanged.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "b1o2o3t4s5t6"
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("email", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_users_id", "users", ["id"])
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    if not _has_table("companies"):
        op.create_table(
            "companies",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("procore_company_id", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_companies_id", "companies", ["id"])
        op.create_index(
            "ix_companies_procore_company_id",
            "companies",
            ["procore_company_id"],
            unique=True,
        )

    if not _has_table("user_companies"):
        op.create_table(
            "user_companies",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_user_companies_id", "user_companies", ["id"])

    if not _has_table("projects"):
        op.create_table(
            "projects",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("procore_project_id", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("status", sa.String(), nullable=True),
            sa.Column("last_sync_at", sa.DateTime(), nullable=True),
            sa.Column("sync_status", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "company_id",
                "procore_project_id",
                name="uq_projects_company_procore_id",
            ),
        )
        op.create_index("ix_projects_id", "projects", ["id"])
        op.create_index("ix_projects_company_id", "projects", ["company_id"])
        op.create_index("ix_projects_procore_project_id", "projects", ["procore_project_id"])

    if not _has_table("job_queue"):
        op.create_table(
            "job_queue",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("job_type", sa.String(), nullable=False),
            sa.Column("status", sa.String(), nullable=True),
            sa.Column("input_data", sa.JSON(), nullable=True),
            sa.Column("output_url", sa.String(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_job_queue_id", "job_queue", ["id"])

    if not _has_table("procore_connections"):
        op.create_table(
            "procore_connections",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("access_token", sa.Text(), nullable=False),
            sa.Column("refresh_token", sa.Text(), nullable=False),
            sa.Column("token_expires_at", sa.DateTime(), nullable=False),
            sa.Column("procore_user_id", sa.String(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_procore_connections_id", "procore_connections", ["id"])
        op.create_index(
            "ix_procore_connections_company_id",
            "procore_connections",
            ["company_id"],
        )

    if not _has_table("usage_logs"):
        op.create_table(
            "usage_logs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("company_id", sa.Integer(), nullable=True),
            sa.Column("action", sa.String(), nullable=False),
            sa.Column("resource_type", sa.String(), nullable=True),
            sa.Column("processing_time", sa.Float(), nullable=True),
            sa.Column("cost", sa.Float(), nullable=True),
            sa.Column("metadata", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_usage_logs_id", "usage_logs", ["id"])
        op.create_index("ix_usage_logs_created_at", "usage_logs", ["created_at"])

    if not _has_table("user_settings"):
        op.create_table(
            "user_settings",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("detection_mode", sa.String(), nullable=True),
            sa.Column("clash_threshold", sa.Float(), nullable=True),
            sa.Column("auto_markup", sa.Boolean(), nullable=True),
            sa.Column("email_notifications", sa.Boolean(), nullable=True),
            sa.Column("slack_webhook", sa.String(), nullable=True),
            sa.Column("preferences", sa.JSON(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id"),
        )
        op.create_index("ix_user_settings_id", "user_settings", ["id"])


def downgrade() -> None:
    # Intentionally empty. This revision may have skipped tables that already
    # existed, so dropping them would destroy a database it did not create.
    pass
