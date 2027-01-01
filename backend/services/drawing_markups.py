"""Validation and persistence for contract-drawing markups."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from errors import DomainValidationError, DrawingNotFound, InspectionRunNotFound
from models.drawing_markup import DrawingMarkup
from models.inspection_run import InspectionRun
from models.models import Drawing
from services.drawing_inspection_layers import (
    InspectionLayerError,
    find_or_create_layer,
    get_layer,
)
from services.drawing_inspection_types import canonicalize_drawing_inspection_type
from services.inspection_vocabulary import (
    VocabCategory,
    canonicalize_vocab_term,
    canonical_terms,
)

INSPECTION_STATUSES = canonical_terms(VocabCategory.INSPECTION_STATUS)
INSPECTION_TYPES = canonical_terms(VocabCategory.INSPECTION_TYPE)

KINDS = ("polyline", "cloud", "arrow", "rect", "text")
MAX_POINTS = 5000
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
_MIN_POINTS = {"polyline": 2, "cloud": 3}
_EXACT_POINTS = {"arrow": 2, "rect": 2, "text": 1}
_FIELD_CATEGORY = {
    "inspection_type": VocabCategory.INSPECTION_TYPE,
    "status": VocabCategory.INSPECTION_STATUS,
}


class MarkupError(DomainValidationError):
    """Raised for input that must be rejected."""


def _canon(value: str | None, field: str) -> str | None:
    if value is None or not str(value).strip():
        return None
    hit = canonicalize_vocab_term(str(value), _FIELD_CATEGORY[field])
    if hit is None:
        raise MarkupError(f"{field} {value!r} is not in the controlled vocabulary")
    return hit


def clean_points(kind: str, points: Any) -> list[list[float]]:
    if kind not in KINDS:
        raise MarkupError(f"kind must be one of {', '.join(KINDS)}")
    if not isinstance(points, (list, tuple)):
        raise MarkupError("points must be a list of [x, y]")
    if len(points) > MAX_POINTS:
        raise MarkupError(f"at most {MAX_POINTS} points")
    out: list[list[float]] = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise MarkupError("each point must be [x, y]")
        try:
            x, y = float(pt[0]), float(pt[1])
        except (TypeError, ValueError) as exc:
            raise MarkupError("point coordinates must be numbers") from exc
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise MarkupError("points are display fractions and must lie in [0, 1]; check the frame")
        out.append([x, y])
    if kind in _EXACT_POINTS and len(out) != _EXACT_POINTS[kind]:
        raise MarkupError(f"{kind} needs exactly {_EXACT_POINTS[kind]} point(s)")
    if kind in _MIN_POINTS and len(out) < _MIN_POINTS[kind]:
        raise MarkupError(f"{kind} needs at least {_MIN_POINTS[kind]} points")
    return out


def _catalog_type(value: str | None) -> str | None:
    return canonicalize_drawing_inspection_type(value)


def _require_catalog_type(value: str | None) -> str:
    canonical = _catalog_type(value)
    if canonical is None:
        raise MarkupError("inspection_type is required and must be a drawing inspection type")
    return canonical


def validate(
    *,
    kind: str,
    points: Any,
    label: str | None,
    inspection_type: str | None,
    status: str | None,
    color: str | None,
    catalog_type: bool = False,
) -> dict[str, Any]:
    pts = clean_points(kind, points)
    text = (label or "").strip() or None
    if kind == "text" and not text:
        raise MarkupError("a text markup needs a label")
    if color is not None and not COLOR_RE.match(color):
        raise MarkupError("color must be #RRGGBB or #RRGGBBAA")
    if catalog_type:
        canon_type = _require_catalog_type(inspection_type)
    else:
        canon_type = _canon(inspection_type, "inspection_type")
    return {
        "kind": kind,
        "points_json": pts,
        "label": text,
        "inspection_type": canon_type,
        "status": _canon(status, "status"),
        "color": color,
    }


MAX_BATCH = 100


def _drawing_or_error(db: Session, drawing_id: int) -> Drawing:
    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        raise DrawingNotFound(
            "drawing {drawing_id} not found".format(drawing_id=drawing_id),
            details={"drawing_id": drawing_id},
        )
    return drawing


def run_belongs_to_drawing(db: Session, drawing_id: int, inspection_run_id: int) -> InspectionRun | None:
    """Return the run when it belongs to this drawing and its project, else None."""
    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        return None
    run = (
        db.query(InspectionRun)
        .filter(
            InspectionRun.id == inspection_run_id,
            InspectionRun.project_id == drawing.project_id,
            InspectionRun.master_drawing_id == drawing_id,
        )
        .first()
    )
    return run


def require_run_for_drawing(db: Session, drawing_id: int, inspection_run_id: int | None) -> InspectionRun:
    """Reject a missing run, another project's run, or a run bound to another drawing."""
    if inspection_run_id is None:
        raise MarkupError("inspection_run_id is required for inspection highlights")
    drawing = _drawing_or_error(db, drawing_id)
    run = (
        db.query(InspectionRun)
        .filter(InspectionRun.id == inspection_run_id, InspectionRun.project_id == drawing.project_id)
        .first()
    )
    if run is None:
        raise InspectionRunNotFound("Inspection run not found")
    if int(run.master_drawing_id) != int(drawing_id):
        raise MarkupError("inspection run is bound to another drawing")
    return run


def optional_run_provenance(
    db: Session, drawing_id: int, inspection_run_id: int | None
) -> int | None:
    """Keep a run id only when it belongs to the open drawing."""
    if inspection_run_id is None:
        return None
    return int(require_run_for_drawing(db, drawing_id, inspection_run_id).id)


def _highlight_scope(
    *,
    drawing_id: int,
    kind: str,
    is_inspection_highlight: bool,
    inspection_type: str | None,
    inspection_run_id: int | None,
    db: Session,
) -> tuple[bool, int | None, int | None, str | None]:
    if is_inspection_highlight:
        if kind != "polyline":
            raise MarkupError("inspection highlights must be polylines")
        canonical = _require_catalog_type(inspection_type)
        try:
            layer = find_or_create_layer(db, drawing_id=drawing_id, inspection_type=canonical)
        except InspectionLayerError as exc:
            raise MarkupError(str(exc)) from exc
        run_id = optional_run_provenance(db, drawing_id, inspection_run_id)
        return True, run_id, int(layer.id), canonical
    if inspection_run_id is not None:
        raise MarkupError("inspection_run_id is only valid for inspection highlights")
    return False, None, None, None


def assert_markup_run_scope(row: DrawingMarkup, inspection_run_id: int | None) -> None:
    """Kept for callers that still pass a run id. Prefer assert_markup_highlight_scope."""
    assert_markup_highlight_scope(row, inspection_type=None, inspection_run_id=inspection_run_id)


def assert_markup_highlight_scope(
    row: DrawingMarkup,
    *,
    inspection_type: str | None,
    inspection_run_id: int | None = None,
) -> None:
    """Layered highlights mutate only inside their catalog type. Unmapped legacy is read-only."""
    if bool(row.is_inspection_highlight):
        if row.inspection_layer_id is None:
            raise MarkupError("unmapped legacy highlights are read-only")
        canonical = _require_catalog_type(inspection_type)
        stored = _catalog_type(row.inspection_type)
        if stored is None or stored != canonical:
            raise MarkupError("markup belongs to another inspection type")
        # Provenance run id is not the mutation scope key for layered highlights.
        del inspection_run_id
        return
    if inspection_run_id is not None:
        raise MarkupError("inspection_run_id is only valid for inspection highlights")
    if inspection_type is not None and str(inspection_type).strip():
        raise MarkupError("inspection_type scope is only valid for inspection highlights")


def create_markup(
    db: Session, *, drawing_id: int, page: int, created_by: str, kind: str, points: Any,
    label: str | None = None, inspection_type: str | None = None, status: str | None = None, color: str | None = None,
    inspection_run_id: int | None = None, is_inspection_highlight: bool = False,
    commit: bool = True,
) -> DrawingMarkup:
    if page < 1:
        raise MarkupError("page starts at 1")
    highlight_requested = bool(is_inspection_highlight)
    fields = validate(
        kind=kind,
        points=points,
        label=label,
        inspection_type=inspection_type,
        status=status,
        color=color,
        catalog_type=highlight_requested,
    )
    highlight, run_id, layer_id, canonical_type = _highlight_scope(
        drawing_id=drawing_id,
        kind=kind,
        is_inspection_highlight=highlight_requested,
        inspection_type=fields["inspection_type"] if highlight_requested else inspection_type,
        inspection_run_id=inspection_run_id,
        db=db,
    )
    if highlight:
        fields["inspection_type"] = canonical_type
    row = DrawingMarkup(
        drawing_id=drawing_id,
        page=page,
        created_by=(created_by or "unknown")[:120],
        inspection_run_id=run_id,
        inspection_layer_id=layer_id,
        is_inspection_highlight=highlight,
        **fields,
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
    return row


def create_markups(
    db: Session,
    *,
    drawing_id: int,
    created_by: str,
    items: list[dict[str, Any]],
) -> list[DrawingMarkup]:
    """Insert every markup in one transaction. A failure rolls the whole save back."""
    if not items:
        raise MarkupError("at least one markup is required")
    if len(items) > MAX_BATCH:
        raise MarkupError(f"at most {MAX_BATCH} markups per save")
    rows: list[DrawingMarkup] = []
    try:
        for item in items:
            rows.append(
                create_markup(
                    db,
                    drawing_id=drawing_id,
                    page=int(item.get("page") or 1),
                    created_by=created_by,
                    kind=str(item.get("kind") or ""),
                    points=item.get("points"),
                    label=item.get("label"),
                    inspection_type=item.get("inspection_type"),
                    status=item.get("status"),
                    color=item.get("color"),
                    inspection_run_id=item.get("inspection_run_id"),
                    is_inspection_highlight=bool(item.get("is_inspection_highlight")),
                    commit=False,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    for row in rows:
        db.refresh(row)
    return rows


def get_markup(db: Session, markup_id: int) -> DrawingMarkup | None:
    row = db.get(DrawingMarkup, markup_id)
    return None if row is None or row.deleted_at is not None else row


def _unmapped_legacy_highlight():
    return (
        DrawingMarkup.is_inspection_highlight.is_(True)
        & DrawingMarkup.inspection_layer_id.is_(None)
        & DrawingMarkup.inspection_run_id.isnot(None)
    )


def _resolve_list_types(inspection_type: str | None) -> tuple[str | None, str | None]:
    if not inspection_type:
        return None, None
    catalog_type = _catalog_type(inspection_type)
    if catalog_type is None:
        return None, _canon(inspection_type, "inspection_type")
    # Catalog types scope highlights only. Do not apply the extraction vocabulary filter.
    return catalog_type, None


def _highlight_visibility_filter(
    db: Session,
    drawing_id: int,
    catalog_type: str | None,
    inspection_run_id: int | None,
):
    if catalog_type is not None:
        try:
            layer = get_layer(db, drawing_id=drawing_id, inspection_type=catalog_type)
        except InspectionLayerError as exc:
            raise MarkupError(str(exc)) from exc
        if layer is None:
            return DrawingMarkup.is_inspection_highlight.is_(False)
        return or_(
            DrawingMarkup.is_inspection_highlight.is_(False),
            DrawingMarkup.inspection_layer_id == int(layer.id),
        )
    if (
        inspection_run_id is not None
        and run_belongs_to_drawing(db, drawing_id, inspection_run_id) is not None
    ):
        return or_(
            DrawingMarkup.is_inspection_highlight.is_(False),
            _unmapped_legacy_highlight()
            & (DrawingMarkup.inspection_run_id == int(inspection_run_id)),
        )
    return DrawingMarkup.is_inspection_highlight.is_(False)


def list_markups(
    db: Session,
    drawing_id: int,
    *,
    page: int | None = None,
    inspection_type: str | None = None,
    status: str | None = None,
    inspection_run_id: int | None = None,
) -> list[DrawingMarkup]:
    catalog_type, vocab_type = _resolve_list_types(inspection_type)
    query = db.query(DrawingMarkup).filter(
        DrawingMarkup.drawing_id == drawing_id,
        DrawingMarkup.deleted_at.is_(None),
        _highlight_visibility_filter(db, drawing_id, catalog_type, inspection_run_id),
    )
    if page is not None:
        query = query.filter(DrawingMarkup.page == page)
    if vocab_type:
        query = query.filter(
            or_(
                DrawingMarkup.is_inspection_highlight.is_(True),
                DrawingMarkup.inspection_type == vocab_type,
            )
        )
    if status:
        query = query.filter(DrawingMarkup.status == _canon(status, "status"))
    return query.order_by(DrawingMarkup.id).all()


def _apply_markup_changes(row: DrawingMarkup, changes: dict[str, Any]) -> None:
    allowed = {"points", "label", "inspection_type", "status", "color"}
    unknown = set(changes) - allowed
    if unknown:
        raise MarkupError(f"cannot change {', '.join(sorted(unknown))}")
    merged = {
        "kind": row.kind,
        "points": changes.get("points", row.points_json),
        "label": changes.get("label", row.label),
        "inspection_type": changes.get("inspection_type", row.inspection_type),
        "status": changes.get("status", row.status),
        "color": changes.get("color", row.color),
    }
    highlight = bool(row.is_inspection_highlight)
    if highlight and "inspection_type" in changes:
        requested = _catalog_type(changes.get("inspection_type"))
        stored = _catalog_type(row.inspection_type)
        if requested is None or stored is None or requested != stored:
            raise MarkupError("cannot move a highlight to another inspection type")
    fields = validate(**merged, catalog_type=highlight)
    for key, value in fields.items():
        setattr(row, key, value)


def update_markup(db: Session, row: DrawingMarkup, changes: dict[str, Any]) -> DrawingMarkup:
    _apply_markup_changes(row, changes)
    db.commit()
    db.refresh(row)
    return row


def delete_markup(db: Session, row: DrawingMarkup) -> None:
    row.deleted_at = datetime.now(timezone.utc)
    db.commit()


def replace_markup_with_pieces(
    db: Session, row: DrawingMarkup, pieces: list[Any]
) -> list[DrawingMarkup]:
    """Replace one highlight with its remaining pieces in a single commit.

    A failed erase no longer keeps a shortened line while the other piece is missing.
    """
    if len(pieces) > MAX_BATCH:
        raise MarkupError(f"at most {MAX_BATCH} pieces")
    if not pieces:
        row.deleted_at = datetime.now(timezone.utc)
        db.commit()
        return []
    try:
        _apply_markup_changes(row, {"points": pieces[0]})
        created: list[DrawingMarkup] = [row]
        for extra in pieces[1:]:
            created.append(
                create_markup(
                    db,
                    drawing_id=int(row.drawing_id),
                    page=int(row.page),
                    created_by=str(row.created_by or "unknown"),
                    kind=str(row.kind),
                    points=extra,
                    label=row.label,
                    inspection_type=row.inspection_type,
                    status=row.status,
                    color=row.color,
                    inspection_run_id=row.inspection_run_id,
                    is_inspection_highlight=bool(row.is_inspection_highlight),
                    commit=False,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    for item in created:
        db.refresh(item)
    return created


def summary(
    db: Session,
    drawing_id: int,
    page: int | None = None,
    inspection_run_id: int | None = None,
    inspection_type: str | None = None,
) -> list[dict[str, Any]]:
    catalog_type, vocab_type = _resolve_list_types(inspection_type)
    query = db.query(DrawingMarkup.inspection_type, DrawingMarkup.status, func.count(DrawingMarkup.id)).filter(
        DrawingMarkup.drawing_id == drawing_id,
        DrawingMarkup.deleted_at.is_(None),
        _highlight_visibility_filter(db, drawing_id, catalog_type, inspection_run_id),
    )
    if page is not None:
        query = query.filter(DrawingMarkup.page == page)
    if vocab_type:
        query = query.filter(
            or_(
                DrawingMarkup.is_inspection_highlight.is_(True),
                DrawingMarkup.inspection_type == vocab_type,
            )
        )
    rows = query.group_by(DrawingMarkup.inspection_type, DrawingMarkup.status).all()
    return sorted(
        ({"inspection_type": t, "status": s, "count": int(c)} for t, s, c in rows),
        key=lambda r: (r["inspection_type"] or "", r["status"] or ""),
    )
