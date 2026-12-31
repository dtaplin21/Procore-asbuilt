"""Add drawing-page inspection type layers for highlight isolation.

Revision ID: t1y2p3e4l5r6
Revises: m1r2u3n4h5l6

Highlights become isolatable by catalog inspection type + drawing + project.
``drawing_inspection_layers`` is the uniqueness bucket. ``inspection_run_id``
stays optional provenance. Unmapped legacy highlights keep their run and a
null layer until a catalog type can be assigned.

Mapped highlights keep ``inspection_run_id`` when present. Run delete may
succeed when only layered highlights remain: a BEFORE DELETE trigger detaches
provenance from layered rows and still blocks while unmapped live legacy
highlights reference the run. Composite ``(inspection_run_id, drawing_id)``
stays ON DELETE RESTRICT so a SET NULL cannot null ``drawing_id``.

Drawing hard-delete still removes markups first (existing trigger and
application path) so layer RESTRICT cannot make drawing delete order-dependent.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "t1y2p3e4l5r6"
down_revision = "m1r2u3n4h5l6"
branch_labels = None
depends_on = None

_CATALOG: tuple[str, ...] = (
    "Civil",
    "Structural",
    "Architectural",
    "Fire Protection",
    "Mechanical Dry",
    "Electrical",
    "Mechanical Wet",
    "Plumbing",
    "Med Gas",
    "Drywall",
    "Suspended Ceiling",
    "Firestopping",
)
_CATALOG_SQL = ", ".join(f"'{name}'" for name in _CATALOG)
_ALIASES: dict[str, str] = {
    "civil": "Civil",
    "structural": "Structural",
    "architectural": "Architectural",
    "fire protection": "Fire Protection",
    "fp": "Fire Protection",
    "mechanical dry": "Mechanical Dry",
    "electrical": "Electrical",
    "mechanical wet": "Mechanical Wet",
    "plumbing": "Plumbing",
    "med gas": "Med Gas",
    "medical gas": "Med Gas",
    "drywall": "Drywall",
    "suspended ceiling": "Suspended Ceiling",
    "firestopping": "Firestopping",
    "fire stopping": "Firestopping",
}

_HIGHLIGHT_SCOPE_SQL = (
    "("
    " ("
    "   is_inspection_highlight IS FALSE"
    "   AND inspection_layer_id IS NULL"
    "   AND inspection_run_id IS NULL"
    " )"
    " OR ("
    "   is_inspection_highlight IS TRUE"
    "   AND deleted_at IS NULL"
    "   AND ("
    "     inspection_layer_id IS NOT NULL"
    "     OR ("
    "       inspection_layer_id IS NULL"
    "       AND inspection_run_id IS NOT NULL"
    "     )"
    "   )"
    " )"
    " OR ("
    "   is_inspection_highlight IS TRUE"
    "   AND deleted_at IS NOT NULL"
    " )"
    ")"
)
_HIGHLIGHT_RUN_SQL = (
    "("
    " (is_inspection_highlight IS FALSE AND inspection_run_id IS NULL)"
    " OR (is_inspection_highlight IS TRUE AND inspection_run_id IS NOT NULL)"
    " OR ("
    "      is_inspection_highlight IS TRUE"
    "      AND deleted_at IS NOT NULL"
    "      AND inspection_run_id IS NULL"
    "    )"
    ")"
)


def _inspector():
    inspector = inspect(op.get_bind())
    inspector.clear_cache()
    return inspector


def _table_exists(name: str) -> bool:
    return _inspector().has_table(name)


def _column_exists(table: str, column: str) -> bool:
    if not _table_exists(table):
        return False
    return column in {col["name"] for col in _inspector().get_columns(table)}


def _unique_names(table: str) -> set[str]:
    if not _table_exists(table):
        return set()
    return {item["name"] for item in _inspector().get_unique_constraints(table) if item.get("name")}


def _fk_names(table: str) -> set[str]:
    if not _table_exists(table):
        return set()
    return {item["name"] for item in _inspector().get_foreign_keys(table) if item.get("name")}


def _check_names(table: str) -> set[str]:
    if not _table_exists(table):
        return set()
    return {item["name"] for item in _inspector().get_check_constraints(table) if item.get("name")}


def _index_names(table: str) -> set[str]:
    if not _table_exists(table):
        return set()
    return {item["name"] for item in _inspector().get_indexes(table) if item.get("name")}


def _canonicalize(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    needle = " ".join(text.lower().replace("_", " ").replace("-", " ").split())
    return _ALIASES.get(needle)


def _ensure_layer(
    bind: sa.Connection,
    *,
    project_id: int,
    drawing_id: int,
    inspection_type: str,
) -> int:
    existing = bind.execute(
        sa.text(
            """
            SELECT id
            FROM drawing_inspection_layers
            WHERE project_id = :project_id
              AND drawing_id = :drawing_id
              AND inspection_type = :inspection_type
            """
        ),
        {
            "project_id": project_id,
            "drawing_id": drawing_id,
            "inspection_type": inspection_type,
        },
    ).scalar()
    if existing is not None:
        return int(existing)
    bind.execute(
        sa.text(
            """
            INSERT INTO drawing_inspection_layers (
                project_id, drawing_id, inspection_type, created_at, updated_at
            )
            VALUES (
                :project_id, :drawing_id, :inspection_type, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """
        ),
        {
            "project_id": project_id,
            "drawing_id": drawing_id,
            "inspection_type": inspection_type,
        },
    )
    created = bind.execute(
        sa.text(
            """
            SELECT id
            FROM drawing_inspection_layers
            WHERE project_id = :project_id
              AND drawing_id = :drawing_id
              AND inspection_type = :inspection_type
            """
        ),
        {
            "project_id": project_id,
            "drawing_id": drawing_id,
            "inspection_type": inspection_type,
        },
    ).scalar_one()
    return int(created)


def _backfill_highlights(bind: sa.Connection) -> dict[str, int]:
    counts = {
        "highlights": 0,
        "mapped": 0,
        "unmapped": 0,
        "layers_inserted": 0,
        "conflict_unmapped": 0,
    }
    rows = list(
        bind.execute(
            sa.text(
                """
                SELECT m.id, m.drawing_id, m.inspection_type, m.inspection_run_id,
                       d.project_id, r.inspection_type AS run_inspection_type,
                       r.project_id AS run_project_id, r.master_drawing_id
                FROM drawing_markups m
                JOIN drawings d ON d.id = m.drawing_id
                LEFT JOIN inspection_runs r ON r.id = m.inspection_run_id
                WHERE m.is_inspection_highlight IS TRUE
                ORDER BY m.id
                """
            )
        ).mappings()
    )
    counts["highlights"] = len(rows)
    layers_before = bind.execute(
        sa.text("SELECT COUNT(*) FROM drawing_inspection_layers")
    ).scalar_one()

    for row in rows:
        drawing_id = int(row["drawing_id"])
        project_id = int(row["project_id"])
        if row["inspection_run_id"] is not None:
            if (
                row["master_drawing_id"] is not None
                and int(row["master_drawing_id"]) != drawing_id
            ) or (
                row["run_project_id"] is not None
                and int(row["run_project_id"]) != project_id
            ):
                raise RuntimeError(
                    "drawing inspection layer backfill aborted: "
                    f"markup {row['id']} run {row['inspection_run_id']} "
                    "failed drawing/project equality"
                )
        markup_canon = _canonicalize(row["inspection_type"])
        run_canon = _canonicalize(row["run_inspection_type"])
        if markup_canon and run_canon and markup_canon != run_canon:
            counts["conflict_unmapped"] += 1
            counts["unmapped"] += 1
            continue
        catalog_type = markup_canon or run_canon
        if catalog_type is None:
            counts["unmapped"] += 1
            continue
        layer_id = _ensure_layer(
            bind,
            project_id=project_id,
            drawing_id=drawing_id,
            inspection_type=catalog_type,
        )
        bind.execute(
            sa.text(
                """
                UPDATE drawing_markups
                SET inspection_layer_id = :layer_id,
                    inspection_type = :inspection_type
                WHERE id = :markup_id
                """
            ),
            {
                "layer_id": layer_id,
                "inspection_type": catalog_type,
                "markup_id": int(row["id"]),
            },
        )
        counts["mapped"] += 1

    layers_after = bind.execute(
        sa.text("SELECT COUNT(*) FROM drawing_inspection_layers")
    ).scalar_one()
    counts["layers_inserted"] = int(layers_after) - int(layers_before)

    invalid_live = bind.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM drawing_markups
            WHERE is_inspection_highlight IS TRUE
              AND deleted_at IS NULL
              AND inspection_layer_id IS NULL
              AND inspection_run_id IS NULL
            """
        )
    ).scalar_one()
    if invalid_live:
        raise RuntimeError(
            "drawing inspection layer backfill aborted: "
            f"{invalid_live} live highlight row(s) have neither layer nor run"
        )

    mismatch = bind.execute(
        sa.text(
            """
            SELECT m.id, m.inspection_layer_id, m.drawing_id, l.drawing_id AS layer_drawing_id,
                   d.project_id AS drawing_project_id, l.project_id AS layer_project_id
            FROM drawing_markups m
            JOIN drawing_inspection_layers l ON l.id = m.inspection_layer_id
            JOIN drawings d ON d.id = m.drawing_id
            WHERE m.inspection_layer_id IS NOT NULL
              AND (
                    l.drawing_id IS DISTINCT FROM m.drawing_id
                 OR l.project_id IS DISTINCT FROM d.project_id
              )
            """
        )
    ).mappings().all()
    if mismatch:
        details = ", ".join(
            f"markup {row['id']} layer {row['inspection_layer_id']}" for row in mismatch
        )
        raise RuntimeError(
            "drawing inspection layer backfill aborted: assigned layer failed "
            f"drawing/project equality ({details})"
        )
    return counts


def _disable_markup_event_immutability(bind: sa.Connection) -> bool:
    if bind.dialect.name != "postgresql":
        return False
    trigger = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM pg_trigger
            WHERE tgname = 'trg_markup_events_immutable'
              AND NOT tgisinternal
            """
        )
    ).scalar()
    if not trigger:
        return False
    bind.execute(
        sa.text(
            "ALTER TABLE inspection_markup_events DISABLE TRIGGER trg_markup_events_immutable"
        )
    )
    return True


def _restore_markup_event_immutability(bind: sa.Connection, disabled: bool) -> None:
    if not disabled:
        return
    bind.execute(
        sa.text(
            "ALTER TABLE inspection_markup_events ENABLE TRIGGER trg_markup_events_immutable"
        )
    )


def _backfill_markup_events(bind: sa.Connection) -> int:
    if not _table_exists("inspection_markup_events"):
        return 0
    if not _column_exists("inspection_markup_events", "inspection_layer_id"):
        return 0
    event_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM inspection_markup_events")
    ).scalar_one()
    if not event_count:
        return 0

    disabled = _disable_markup_event_immutability(bind)
    updated = 0
    try:
        events = list(
            bind.execute(
                sa.text(
                    """
                    SELECT id, markup_entity_id
                    FROM inspection_markup_events
                    ORDER BY id
                    """
                )
            ).mappings()
        )
        markup_layers = {
            int(row["id"]): int(row["inspection_layer_id"])
            for row in bind.execute(
                sa.text(
                    """
                    SELECT id, inspection_layer_id
                    FROM drawing_markups
                    WHERE inspection_layer_id IS NOT NULL
                    """
                )
            ).mappings()
        }
        for event in events:
            entity_id = str(event["markup_entity_id"] or "")
            if not entity_id.isdigit():
                continue
            layer_id = markup_layers.get(int(entity_id))
            if layer_id is None:
                continue
            bind.execute(
                sa.text(
                    """
                    UPDATE inspection_markup_events
                    SET inspection_layer_id = :layer_id
                    WHERE id = :event_id
                    """
                ),
                {"layer_id": layer_id, "event_id": int(event["id"])},
            )
            updated += 1
    finally:
        _restore_markup_event_immutability(bind, disabled)
    return updated


def _drop_run_release_trigger(bind: sa.Connection) -> None:
    if bind.dialect.name != "postgresql":
        return
    bind.execute(
        sa.text(
            "DROP TRIGGER IF EXISTS trg_inspection_runs_release_soft_deleted_highlights ON inspection_runs"
        )
    )
    bind.execute(
        sa.text(
            "DROP FUNCTION IF EXISTS trg_inspection_runs_release_soft_deleted_highlights()"
        )
    )
    bind.execute(
        sa.text(
            "DROP TRIGGER IF EXISTS trg_inspection_runs_release_highlight_provenance ON inspection_runs"
        )
    )
    bind.execute(
        sa.text(
            "DROP FUNCTION IF EXISTS trg_inspection_runs_release_highlight_provenance()"
        )
    )


def _create_run_release_trigger(bind: sa.Connection) -> None:
    if bind.dialect.name != "postgresql":
        return
    _drop_run_release_trigger(bind)
    bind.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION trg_inspection_runs_release_highlight_provenance()
            RETURNS trigger AS $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM drawing_markups
                    WHERE inspection_run_id = OLD.id
                      AND is_inspection_highlight IS TRUE
                      AND deleted_at IS NULL
                      AND inspection_layer_id IS NULL
                ) THEN
                    RAISE EXCEPTION
                        'Cannot delete inspection run % while unmapped legacy highlights remain',
                        OLD.id
                        USING ERRCODE = 'foreign_key_violation';
                END IF;

                UPDATE drawing_markups
                SET inspection_run_id = NULL
                WHERE inspection_run_id = OLD.id
                  AND is_inspection_highlight IS TRUE
                  AND (
                        inspection_layer_id IS NOT NULL
                     OR deleted_at IS NOT NULL
                  );
                RETURN OLD;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )
    bind.execute(
        sa.text(
            """
            CREATE TRIGGER trg_inspection_runs_release_highlight_provenance
            BEFORE DELETE ON inspection_runs
            FOR EACH ROW
            EXECUTE FUNCTION trg_inspection_runs_release_highlight_provenance();
            """
        )
    )


def _restore_legacy_run_release_trigger(bind: sa.Connection) -> None:
    if bind.dialect.name != "postgresql":
        return
    _drop_run_release_trigger(bind)
    bind.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION trg_inspection_runs_release_soft_deleted_highlights()
            RETURNS trigger AS $$
            BEGIN
                UPDATE drawing_markups
                SET inspection_run_id = NULL
                WHERE inspection_run_id = OLD.id
                  AND is_inspection_highlight IS TRUE
                  AND deleted_at IS NOT NULL;
                RETURN OLD;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )
    bind.execute(
        sa.text(
            """
            CREATE TRIGGER trg_inspection_runs_release_soft_deleted_highlights
            BEFORE DELETE ON inspection_runs
            FOR EACH ROW
            EXECUTE FUNCTION trg_inspection_runs_release_soft_deleted_highlights();
            """
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    if not _table_exists("drawings") or not _table_exists("drawing_markups"):
        raise RuntimeError(
            "drawing inspection layers revision requires drawings and drawing_markups"
        )
    if not _table_exists("inspection_runs"):
        raise RuntimeError("drawing inspection layers revision requires inspection_runs")

    if "uq_drawings_id_project_id" not in _unique_names("drawings"):
        op.create_unique_constraint(
            "uq_drawings_id_project_id",
            "drawings",
            ["id", "project_id"],
        )

    if not _table_exists("drawing_inspection_layers"):
        op.create_table(
            "drawing_inspection_layers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("drawing_id", sa.Integer(), nullable=False),
            sa.Column("inspection_type", sa.String(length=80), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.CheckConstraint(
                f"inspection_type IN ({_CATALOG_SQL})",
                name="ck_drawing_inspection_layers_inspection_type",
            ),
            sa.UniqueConstraint(
                "project_id",
                "drawing_id",
                "inspection_type",
                name="uq_drawing_inspection_layers_project_drawing_type",
            ),
            sa.UniqueConstraint(
                "id",
                "drawing_id",
                name="uq_drawing_inspection_layers_id_drawing",
            ),
            sa.UniqueConstraint(
                "id",
                "drawing_id",
                "inspection_type",
                name="uq_drawing_inspection_layers_id_drawing_type",
            ),
            sa.ForeignKeyConstraint(
                ["project_id"],
                ["projects.id"],
                ondelete="CASCADE",
                name="fk_drawing_inspection_layers_project_id",
            ),
            sa.ForeignKeyConstraint(
                ["drawing_id"],
                ["drawings.id"],
                ondelete="CASCADE",
                name="fk_drawing_inspection_layers_drawing_id",
            ),
            sa.ForeignKeyConstraint(
                ["drawing_id", "project_id"],
                ["drawings.id", "drawings.project_id"],
                ondelete="CASCADE",
                name="fk_drawing_inspection_layers_drawing_project",
            ),
        )

    if not _column_exists("drawing_markups", "inspection_layer_id"):
        op.add_column(
            "drawing_markups",
            sa.Column("inspection_layer_id", sa.Integer(), nullable=True),
        )

    highlight_counts = _backfill_highlights(bind)

    if "ck_drawing_markups_highlight_run" in _check_names("drawing_markups"):
        op.drop_constraint(
            "ck_drawing_markups_highlight_run",
            "drawing_markups",
            type_="check",
        )
    if "ck_drawing_markups_highlight_scope" not in _check_names("drawing_markups"):
        op.create_check_constraint(
            "ck_drawing_markups_highlight_scope",
            "drawing_markups",
            _HIGHLIGHT_SCOPE_SQL,
        )
    if "fk_drawing_markups_inspection_layer_drawing" not in _fk_names("drawing_markups"):
        op.create_foreign_key(
            "fk_drawing_markups_inspection_layer_drawing",
            "drawing_markups",
            "drawing_inspection_layers",
            ["inspection_layer_id", "drawing_id"],
            ["id", "drawing_id"],
            ondelete="RESTRICT",
        )
    if "ix_drawing_markups_drawing_id_inspection_layer_id_live" not in _index_names(
        "drawing_markups"
    ):
        op.create_index(
            "ix_drawing_markups_drawing_id_inspection_layer_id_live",
            "drawing_markups",
            ["drawing_id", "inspection_layer_id"],
            postgresql_where=sa.text("deleted_at IS NULL"),
        )
    if "ix_drawing_markups_inspection_layer_id" not in _index_names("drawing_markups"):
        op.create_index(
            "ix_drawing_markups_inspection_layer_id",
            "drawing_markups",
            ["inspection_layer_id"],
            postgresql_where=sa.text("inspection_layer_id IS NOT NULL"),
        )

    events_backfilled = 0
    if _table_exists("inspection_markup_events"):
        if not _column_exists("inspection_markup_events", "inspection_layer_id"):
            op.add_column(
                "inspection_markup_events",
                sa.Column("inspection_layer_id", sa.Integer(), nullable=True),
            )
        events_backfilled = _backfill_markup_events(bind)

    _create_run_release_trigger(bind)

    print(
        "drawing inspection layer backfill: "
        + ", ".join(f"{key}={value}" for key, value in highlight_counts.items())
        + f", events_backfilled={events_backfilled}"
    )


def downgrade() -> None:
    bind = op.get_bind()
    if _table_exists("drawing_markups") and _column_exists(
        "drawing_markups", "inspection_layer_id"
    ):
        blocked = bind.execute(
            sa.text(
                """
                SELECT COUNT(*)
                FROM drawing_markups
                WHERE is_inspection_highlight IS TRUE
                  AND deleted_at IS NULL
                  AND inspection_layer_id IS NOT NULL
                  AND inspection_run_id IS NULL
                """
            )
        ).scalar_one()
        if blocked:
            raise RuntimeError(
                "cannot downgrade drawing inspection layers: "
                f"{blocked} live layered highlight(s) have no inspection_run_id"
            )

    _restore_legacy_run_release_trigger(bind)

    if _table_exists("inspection_markup_events") and _column_exists(
        "inspection_markup_events", "inspection_layer_id"
    ):
        op.drop_column("inspection_markup_events", "inspection_layer_id")

    if _table_exists("drawing_markups"):
        if "ix_drawing_markups_inspection_layer_id" in _index_names("drawing_markups"):
            op.drop_index(
                "ix_drawing_markups_inspection_layer_id",
                table_name="drawing_markups",
            )
        if "ix_drawing_markups_drawing_id_inspection_layer_id_live" in _index_names(
            "drawing_markups"
        ):
            op.drop_index(
                "ix_drawing_markups_drawing_id_inspection_layer_id_live",
                table_name="drawing_markups",
            )
        if "fk_drawing_markups_inspection_layer_drawing" in _fk_names("drawing_markups"):
            op.drop_constraint(
                "fk_drawing_markups_inspection_layer_drawing",
                "drawing_markups",
                type_="foreignkey",
            )
        if "ck_drawing_markups_highlight_scope" in _check_names("drawing_markups"):
            op.drop_constraint(
                "ck_drawing_markups_highlight_scope",
                "drawing_markups",
                type_="check",
            )
        if "ck_drawing_markups_highlight_run" not in _check_names("drawing_markups"):
            op.create_check_constraint(
                "ck_drawing_markups_highlight_run",
                "drawing_markups",
                _HIGHLIGHT_RUN_SQL,
            )
        if _column_exists("drawing_markups", "inspection_layer_id"):
            op.drop_column("drawing_markups", "inspection_layer_id")

    if _table_exists("drawing_inspection_layers"):
        op.drop_table("drawing_inspection_layers")

    if "uq_drawings_id_project_id" in _unique_names("drawings"):
        op.drop_constraint(
            "uq_drawings_id_project_id",
            "drawings",
            type_="unique",
        )
