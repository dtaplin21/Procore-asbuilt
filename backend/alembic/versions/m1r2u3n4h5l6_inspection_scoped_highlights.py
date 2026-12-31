"""Scope inspection highlights to a single inspection run.

Revision ID: m1r2u3n4h5l6
Revises: a9u8t7h6p5w4

Highlights were previously drawing-scoped polylines labelled ``Inspected`` or
``Inspected:{...}``. This revision attaches each highlight to exactly one
``inspection_runs`` row on the same drawing.

Matching is unambiguous only:
- label ``inspectionNumber`` equals exactly one ``procore_inspection_id`` on the drawing
- else the number is an integer equal to exactly one run id on the drawing
- else, if the drawing has exactly one run, attach unmatched highlights to that run
- remaining unmatched highlights get one legacy run per drawing
  (``legacy_highlight_backfill``); the latest run is never chosen

Drawing hard-delete:
``drawings`` CASCADE to both ``drawing_markups`` and ``inspection_runs``.
``ON DELETE RESTRICT`` from highlights to runs would make drawing delete
order-dependent. Raw ``DELETE FROM drawings`` is ordered by a ``BEFORE DELETE``
trigger that removes that drawing's markups first. The application hard-delete
path also deletes markups before ``db.delete(drawing)``, because the ORM
cascade deletes ``inspection_runs`` before the drawing row. Direct run delete
remains blocked while live highlights reference the run.

Soft-deleted highlights:
Product markup delete is a tombstone (``deleted_at``). ``RESTRICT`` would let
those tombstones block run delete forever. Run-delete 409 / RESTRICT applies
only to live highlights (``deleted_at IS NULL``). A ``BEFORE DELETE`` trigger
on ``inspection_runs`` clears ``inspection_run_id`` on already soft-deleted
highlights so the tombstone rows can remain without pinning the run.
"""

from __future__ import annotations

import json
import re
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "m1r2u3n4h5l6"
down_revision = "a9u8t7h6p5w4"
branch_labels = None
depends_on = None

_HIGHLIGHT_PREFIX = "Inspected:"
_LEGACY_LABEL = "Inspected"
_INTEGER_RE = re.compile(r"^[0-9]+$")
_LEGACY_INSPECTION_TYPE = "legacy_highlight_backfill"


def _column_exists(table: str, column: str) -> bool:
    bind = op.get_bind()
    return column in {col["name"] for col in inspect(bind).get_columns(table)}


def _parse_inspection_number(label: str | None) -> str:
    if label == _LEGACY_LABEL:
        return ""
    if not label or not label.startswith(_HIGHLIGHT_PREFIX):
        return ""
    try:
        parsed = json.loads(label[len(_HIGHLIGHT_PREFIX) :])
    except (TypeError, ValueError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    return str(parsed.get("inspectionNumber") or "").strip()


def _as_run_id(inspection_number: str) -> int | None:
    if not inspection_number or not _INTEGER_RE.fullmatch(inspection_number):
        return None
    return int(inspection_number)


def _load_runs(bind: sa.Connection) -> dict[int, list[dict[str, Any]]]:
    rows = bind.execute(
        sa.text(
            """
            SELECT id, project_id, master_drawing_id, procore_inspection_id
            FROM inspection_runs
            """
        )
    ).mappings()
    by_drawing: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_drawing.setdefault(int(row["master_drawing_id"]), []).append(dict(row))
    return by_drawing


def _match_run(
    inspection_number: str,
    runs: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    if inspection_number:
        procore_matches = [
            run
            for run in runs
            if run.get("procore_inspection_id") is not None
            and str(run["procore_inspection_id"]) == inspection_number
        ]
        if len(procore_matches) == 1:
            return procore_matches[0], "procore_inspection_id"
        run_id = _as_run_id(inspection_number)
        if run_id is not None:
            id_matches = [run for run in runs if int(run["id"]) == run_id]
            if len(id_matches) == 1:
                return id_matches[0], "run_id"
    if len(runs) == 1:
        return runs[0], "single_run"
    return None, None


def _backfill_highlights(bind: sa.Connection) -> dict[str, int]:
    counts = {
        "highlights": 0,
        "matched_procore_inspection_id": 0,
        "matched_run_id": 0,
        "matched_single_run": 0,
        "legacy_runs_inserted": 0,
        "attached_to_legacy": 0,
        "unmatched_after_backfill": 0,
    }
    bind.execute(
        sa.text(
            """
            UPDATE drawing_markups
            SET is_inspection_highlight = true
            WHERE kind = 'polyline'
              AND (label = 'Inspected' OR label LIKE 'Inspected:%')
            """
        )
    )
    highlights = list(
        bind.execute(
            sa.text(
                """
                SELECT m.id, m.drawing_id, m.label, d.project_id
                FROM drawing_markups m
                JOIN drawings d ON d.id = m.drawing_id
                WHERE m.is_inspection_highlight IS TRUE
                ORDER BY m.id
                """
            )
        ).mappings()
    )
    counts["highlights"] = len(highlights)
    runs_by_drawing = _load_runs(bind)
    unmatched_by_drawing: dict[int, list[dict[str, Any]]] = {}

    for highlight in highlights:
        drawing_id = int(highlight["drawing_id"])
        runs = runs_by_drawing.get(drawing_id, [])
        inspection_number = _parse_inspection_number(highlight["label"])
        matched, method = _match_run(inspection_number, runs)
        if matched is None:
            unmatched_by_drawing.setdefault(drawing_id, []).append(dict(highlight))
            continue
        bind.execute(
            sa.text(
                """
                UPDATE drawing_markups
                SET inspection_run_id = :run_id
                WHERE id = :markup_id
                """
            ),
            {"run_id": int(matched["id"]), "markup_id": int(highlight["id"])},
        )
        if method == "procore_inspection_id":
            counts["matched_procore_inspection_id"] += 1
        elif method == "run_id":
            counts["matched_run_id"] += 1
        elif method == "single_run":
            counts["matched_single_run"] += 1

    inspection_type_exists = _column_exists("inspection_runs", "inspection_type")
    for drawing_id, unmatched in unmatched_by_drawing.items():
        project_id = int(unmatched[0]["project_id"])
        insert_cols = [
            "project_id",
            "master_drawing_id",
            "status",
            "progress_json",
        ]
        insert_vals = [
            ":project_id",
            ":drawing_id",
            "'complete'",
            "CAST(:progress_json AS json)",
        ]
        params: dict[str, Any] = {
            "project_id": project_id,
            "drawing_id": drawing_id,
            "progress_json": json.dumps({"legacy_unassigned_highlights": True}),
        }
        if inspection_type_exists:
            insert_cols.append("inspection_type")
            insert_vals.append(":inspection_type")
            params["inspection_type"] = _LEGACY_INSPECTION_TYPE
        legacy_id = bind.execute(
            sa.text(
                f"""
                INSERT INTO inspection_runs ({", ".join(insert_cols)})
                VALUES ({", ".join(insert_vals)})
                RETURNING id
                """
            ),
            params,
        ).scalar_one()
        counts["legacy_runs_inserted"] += 1
        markup_ids = [int(row["id"]) for row in unmatched]
        bind.execute(
            sa.text(
                """
                UPDATE drawing_markups
                SET inspection_run_id = :run_id
                WHERE id IN :markup_ids
                """
            ).bindparams(sa.bindparam("markup_ids", expanding=True)),
            {"run_id": int(legacy_id), "markup_ids": markup_ids},
        )
        counts["attached_to_legacy"] += len(markup_ids)

    remaining = bind.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM drawing_markups
            WHERE is_inspection_highlight IS TRUE
              AND inspection_run_id IS NULL
            """
        )
    ).scalar_one()
    counts["unmatched_after_backfill"] = int(remaining)
    if remaining:
        raise RuntimeError(
            "inspection highlight backfill aborted: "
            f"{remaining} highlight row(s) still have null inspection_run_id"
        )

    mismatch = bind.execute(
        sa.text(
            """
            SELECT m.id, m.drawing_id, m.inspection_run_id,
                   r.master_drawing_id, r.project_id AS run_project_id,
                   d.project_id AS drawing_project_id
            FROM drawing_markups m
            JOIN inspection_runs r ON r.id = m.inspection_run_id
            JOIN drawings d ON d.id = m.drawing_id
            WHERE m.is_inspection_highlight IS TRUE
              AND (
                    r.master_drawing_id IS DISTINCT FROM m.drawing_id
                 OR r.project_id IS DISTINCT FROM d.project_id
              )
            """
        )
    ).mappings().all()
    if mismatch:
        details = ", ".join(
            f"markup {row['id']} run {row['inspection_run_id']}" for row in mismatch
        )
        raise RuntimeError(
            "inspection highlight backfill aborted: assigned run failed "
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


def _event_payload(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _backfill_markup_events(bind: sa.Connection) -> int:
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
                    SELECT id, drawing_id, markup_entity_id, payload_json
                    FROM inspection_markup_events
                    ORDER BY id
                    """
                )
            ).mappings()
        )
        runs_by_drawing = _load_runs(bind)
        markup_runs = {
            int(row["id"]): int(row["inspection_run_id"])
            for row in bind.execute(
                sa.text(
                    """
                    SELECT id, inspection_run_id
                    FROM drawing_markups
                    WHERE inspection_run_id IS NOT NULL
                    """
                )
            ).mappings()
        }
        for event in events:
            drawing_id = int(event["drawing_id"])
            runs = runs_by_drawing.get(drawing_id, [])
            run_ids = {int(run["id"]) for run in runs}
            payload = _event_payload(event["payload_json"])
            chosen: int | None = None

            for key in ("inspectionRunId", "inspection_run_id"):
                raw_id = payload.get(key)
                if raw_id is None or raw_id == "":
                    continue
                try:
                    candidate = int(raw_id)
                except (TypeError, ValueError):
                    continue
                if candidate in run_ids:
                    chosen = candidate
                    break

            if chosen is None:
                entity_id = str(event["markup_entity_id"] or "")
                if entity_id.isdigit() and int(entity_id) in markup_runs:
                    candidate = markup_runs[int(entity_id)]
                    if candidate in run_ids:
                        chosen = candidate

            if chosen is None:
                label = payload.get("label")
                if isinstance(label, str) and (
                    label == _LEGACY_LABEL or label.startswith(_HIGHLIGHT_PREFIX)
                ):
                    matched, _method = _match_run(_parse_inspection_number(label), runs)
                    if matched is not None:
                        chosen = int(matched["id"])

            if chosen is None:
                continue
            bind.execute(
                sa.text(
                    """
                    UPDATE inspection_markup_events
                    SET inspection_run_id = :run_id
                    WHERE id = :event_id
                    """
                ),
                {"run_id": chosen, "event_id": int(event["id"])},
            )
            updated += 1
    finally:
        _restore_markup_event_immutability(bind, disabled)
    return updated


def _create_delete_guards(bind: sa.Connection) -> None:
    if bind.dialect.name != "postgresql":
        return
    bind.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION trg_drawings_delete_markups_first()
            RETURNS trigger AS $$
            BEGIN
                DELETE FROM drawing_markups WHERE drawing_id = OLD.id;
                RETURN OLD;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )
    bind.execute(
        sa.text(
            """
            CREATE TRIGGER trg_drawings_delete_markups_first
            BEFORE DELETE ON drawings
            FOR EACH ROW
            EXECUTE FUNCTION trg_drawings_delete_markups_first();
            """
        )
    )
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


def _drop_delete_guards(bind: sa.Connection) -> None:
    if bind.dialect.name != "postgresql":
        return
    bind.execute(
        sa.text("DROP TRIGGER IF EXISTS trg_drawings_delete_markups_first ON drawings")
    )
    bind.execute(sa.text("DROP FUNCTION IF EXISTS trg_drawings_delete_markups_first()"))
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


def upgrade() -> None:
    bind = op.get_bind()

    op.create_unique_constraint(
        "uq_inspection_runs_id_master_drawing",
        "inspection_runs",
        ["id", "master_drawing_id"],
    )

    op.add_column(
        "drawing_markups",
        sa.Column("inspection_run_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "drawing_markups",
        sa.Column(
            "is_inspection_highlight",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    highlight_counts = _backfill_highlights(bind)

    op.create_check_constraint(
        "ck_drawing_markups_highlight_run",
        "drawing_markups",
        "("
        " (is_inspection_highlight IS FALSE AND inspection_run_id IS NULL)"
        " OR (is_inspection_highlight IS TRUE AND inspection_run_id IS NOT NULL)"
        " OR ("
        "      is_inspection_highlight IS TRUE"
        "      AND deleted_at IS NOT NULL"
        "      AND inspection_run_id IS NULL"
        "    )"
        ")",
    )
    op.create_foreign_key(
        "fk_drawing_markups_inspection_run_id",
        "drawing_markups",
        "inspection_runs",
        ["inspection_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_drawing_markups_inspection_run_drawing",
        "drawing_markups",
        "inspection_runs",
        ["inspection_run_id", "drawing_id"],
        ["id", "master_drawing_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_drawing_markups_drawing_id_inspection_run_id_live",
        "drawing_markups",
        ["drawing_id", "inspection_run_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_drawing_markups_inspection_run_id",
        "drawing_markups",
        ["inspection_run_id"],
        postgresql_where=sa.text("inspection_run_id IS NOT NULL"),
    )

    op.add_column(
        "inspection_markup_events",
        sa.Column("inspection_run_id", sa.Integer(), nullable=True),
    )
    events_backfilled = _backfill_markup_events(bind)
    _create_delete_guards(bind)

    print(
        "inspection-scoped highlight backfill: "
        + ", ".join(f"{key}={value}" for key, value in highlight_counts.items())
        + f", events_backfilled={events_backfilled}"
    )


def downgrade() -> None:
    bind = op.get_bind()
    _drop_delete_guards(bind)

    op.drop_column("inspection_markup_events", "inspection_run_id")
    op.drop_index(
        "ix_drawing_markups_inspection_run_id",
        table_name="drawing_markups",
    )
    op.drop_index(
        "ix_drawing_markups_drawing_id_inspection_run_id_live",
        table_name="drawing_markups",
    )
    op.drop_constraint(
        "fk_drawing_markups_inspection_run_drawing",
        "drawing_markups",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_drawing_markups_inspection_run_id",
        "drawing_markups",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_drawing_markups_highlight_run",
        "drawing_markups",
        type_="check",
    )
    op.drop_column("drawing_markups", "is_inspection_highlight")
    op.drop_column("drawing_markups", "inspection_run_id")
    op.drop_constraint(
        "uq_inspection_runs_id_master_drawing",
        "inspection_runs",
        type_="unique",
    )

    if _column_exists("inspection_runs", "inspection_type"):
        bind.execute(
            sa.text(
                """
                DELETE FROM inspection_runs
                WHERE inspection_type = :inspection_type
                  AND progress_json ->> 'legacy_unassigned_highlights' = 'true'
                """
            ),
            {"inspection_type": _LEGACY_INSPECTION_TYPE},
        )
    else:
        bind.execute(
            sa.text(
                """
                DELETE FROM inspection_runs
                WHERE progress_json ->> 'legacy_unassigned_highlights' = 'true'
                """
            )
        )
