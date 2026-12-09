"""add offline field sync tables (devices, markup events, conflicts)

Revision ID: o1f2f3l4i5n6
Revises: 6dd2129db6b0
Create Date: 2026-12-09

Hardened offline sync schema:
- registered_devices (High priority, revoke-only, partial index on inactive)
- inspection_markup_events (append-only enforced by Postgres trigger, server_seq cursor, CHECK constraints)
- sync_conflicts (review workflow, raw_event preserved, partial index on open)

See Notes/architectural-impact/offline-field-sync-decisions.md.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision = "o1f2f3l4i5n6"
down_revision = "6dd2129db6b0"
branch_labels = None
depends_on = None

_JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _table_exists(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _table_exists("registered_devices"):
        op.create_table(
            "registered_devices",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("device_key", sa.String(length=128), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("platform", sa.String(length=32), nullable=False),
            sa.Column("os_version", sa.String(length=32), nullable=True),
            sa.Column("app_version", sa.String(length=64), nullable=True),
            sa.Column("device_model", sa.String(length=64), nullable=True),
            sa.Column("label", sa.String(length=120), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
            sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "revoked_by_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=True,
            ),
            sa.CheckConstraint(
                "status IN ('active', 'revoked', 'lost')",
                name="ck_registered_devices_status_valid",
            ),
            sa.UniqueConstraint("device_key", name="uq_registered_devices_device_key"),
        )
        op.create_index("ix_registered_devices_user_id", "registered_devices", ["user_id"])
        op.create_index(
            "ix_registered_devices_inactive",
            "registered_devices",
            ["id"],
            postgresql_where=sa.text("status <> 'active'"),
        )

    if not _table_exists("inspection_markup_events"):
        op.create_table(
            "inspection_markup_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("server_seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
            sa.Column("client_event_id", sa.String(length=64), nullable=False),
            sa.Column(
                "device_id",
                sa.Integer(),
                sa.ForeignKey("registered_devices.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column(
                "drawing_id",
                sa.Integer(),
                sa.ForeignKey("drawings.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("drawing_revision_token", sa.String(length=128), nullable=False),
            sa.Column("page", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("event_kind", sa.String(length=16), nullable=False),
            sa.Column("apply_status", sa.String(length=16), nullable=False, server_default="applied"),
            sa.Column("markup_entity_id", sa.String(length=64), nullable=False),
            sa.Column(
                "target_event_id",
                sa.Integer(),
                sa.ForeignKey("inspection_markup_events.id", ondelete="RESTRICT"),
                nullable=True,
            ),
            sa.Column("payload_schema_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("payload_json", _JSONB, nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "event_kind IN ('create', 'amend', 'void')",
                name="ck_inspection_markup_events_event_kind_valid",
            ),
            sa.CheckConstraint(
                "apply_status IN ('applied', 'stale_revision', 'rejected')",
                name="ck_inspection_markup_events_apply_status_valid",
            ),
            sa.CheckConstraint(
                "(event_kind = 'create' AND target_event_id IS NULL) OR "
                "(event_kind IN ('amend', 'void') AND target_event_id IS NOT NULL)",
                name="ck_inspection_markup_events_target_matches_kind",
            ),
            sa.CheckConstraint(
                "(event_kind = 'void' AND payload_json IS NULL) OR "
                "(event_kind <> 'void' AND payload_json IS NOT NULL)",
                name="ck_inspection_markup_events_payload_matches_kind",
            ),
            sa.UniqueConstraint(
                "device_id",
                "client_event_id",
                name="uq_inspection_markup_events_device_client_event",
            ),
            sa.UniqueConstraint("server_seq", name="uq_inspection_markup_events_server_seq"),
        )
        op.create_index(
            "ix_inspection_markup_events_drawing_seq",
            "inspection_markup_events",
            ["drawing_id", "server_seq"],
        )
        op.create_index("ix_inspection_markup_events_project_id", "inspection_markup_events", ["project_id"])
        op.create_index(
            "ix_inspection_markup_events_markup_entity_id",
            "inspection_markup_events",
            ["markup_entity_id"],
        )
        op.create_index(
            "ix_inspection_markup_events_target_event_id",
            "inspection_markup_events",
            ["target_event_id"],
            postgresql_where=sa.text("target_event_id IS NOT NULL"),
        )

        # Enforce append-only at the Postgres level (no UPDATE, DELETE, or TRUNCATE).
        if op.get_bind().dialect.name == "postgresql":
            op.execute(
                """
                CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
                BEGIN
                    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                        USING ERRCODE = 'integrity_constraint_violation';
                END;
                $$ LANGUAGE plpgsql;
                """
            )
            op.execute(
                """
                CREATE TRIGGER trg_markup_events_immutable
                BEFORE UPDATE OR DELETE ON inspection_markup_events
                FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
                """
            )
            op.execute(
                """
                CREATE TRIGGER trg_markup_events_no_truncate
                BEFORE TRUNCATE ON inspection_markup_events
                FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
                """
            )

    if not _table_exists("sync_conflicts"):
        op.create_table(
            "sync_conflicts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("drawing_id", sa.Integer(), sa.ForeignKey("drawings.id", ondelete="RESTRICT"), nullable=True),
            sa.Column(
                "device_id",
                sa.Integer(),
                sa.ForeignKey("registered_devices.id", ondelete="RESTRICT"),
                nullable=True,
            ),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column(
                "markup_event_id",
                sa.Integer(),
                sa.ForeignKey("inspection_markup_events.id", ondelete="RESTRICT"),
                nullable=True,
            ),
            sa.Column("client_event_id", sa.String(length=64), nullable=False),
            sa.Column("conflict_kind", sa.String(length=32), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
            sa.Column("detail_json", _JSONB, nullable=True),
            sa.Column("detail_text", sa.Text(), nullable=True),
            sa.Column("raw_event", _JSONB, nullable=False),
            sa.Column("resolution", sa.String(length=32), nullable=True),
            sa.Column(
                "resolved_by_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=True,
            ),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "conflict_kind IN ('stale_revision', 'unknown_target', 'auth_expired', "
                "'device_revoked', 'validation_failed', 'divergent_duplicate')",
                name="ck_sync_conflicts_conflict_kind_valid",
            ),
            sa.CheckConstraint(
                "status IN ('open', 'resolved', 'dismissed')",
                name="ck_sync_conflicts_status_valid",
            ),
            sa.CheckConstraint(
                "resolution IS NULL OR resolution IN "
                "('reapplied_to_new_revision', 'discarded', 'manually_merged')",
                name="ck_sync_conflicts_resolution_valid",
            ),
            sa.CheckConstraint(
                "(status = 'open' AND resolved_at IS NULL) OR "
                "(status <> 'open' AND resolved_at IS NOT NULL AND resolved_by_user_id IS NOT NULL)",
                name="ck_sync_conflicts_resolution_audit_complete",
            ),
            sa.UniqueConstraint(
                "device_id",
                "client_event_id",
                "conflict_kind",
                name="uq_sync_conflicts_device_event_kind",
            ),
        )
        op.create_index(
            "ix_sync_conflicts_open",
            "sync_conflicts",
            ["drawing_id", "created_at"],
            postgresql_where=sa.text("status = 'open'"),
        )
        op.create_index(
            "ix_sync_conflicts_markup_event_id",
            "sync_conflicts",
            ["markup_event_id"],
            postgresql_where=sa.text("markup_event_id IS NOT NULL"),
        )


def downgrade() -> None:
    if _table_exists("sync_conflicts"):
        op.drop_index("ix_sync_conflicts_markup_event_id", table_name="sync_conflicts")
        op.drop_index("ix_sync_conflicts_open", table_name="sync_conflicts")
        op.drop_table("sync_conflicts")

    if _table_exists("inspection_markup_events"):
        if op.get_bind().dialect.name == "postgresql":
            op.execute(
                "DROP TRIGGER IF EXISTS trg_markup_events_no_truncate ON inspection_markup_events"
            )
            op.execute(
                "DROP TRIGGER IF EXISTS trg_markup_events_immutable ON inspection_markup_events"
            )
        op.drop_index("ix_inspection_markup_events_target_event_id", table_name="inspection_markup_events")
        op.drop_index("ix_inspection_markup_events_markup_entity_id", table_name="inspection_markup_events")
        op.drop_index("ix_inspection_markup_events_project_id", table_name="inspection_markup_events")
        op.drop_index("ix_inspection_markup_events_drawing_seq", table_name="inspection_markup_events")
        op.drop_table("inspection_markup_events")
        if op.get_bind().dialect.name == "postgresql":
            op.execute("DROP FUNCTION IF EXISTS forbid_mutation()")

    if _table_exists("registered_devices"):
        op.drop_index("ix_registered_devices_inactive", table_name="registered_devices")
        op.drop_index("ix_registered_devices_user_id", table_name="registered_devices")
        op.drop_table("registered_devices")
