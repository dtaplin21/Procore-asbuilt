"""Find or create the highlight layer for one drawing and catalog type."""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from errors import DomainValidationError, DrawingNotFound
from models.drawing_inspection_layer import DrawingInspectionLayer
from models.models import Drawing
from services.drawing_inspection_types import require_drawing_inspection_type


class InspectionLayerError(DomainValidationError):
    """Raised when a drawing inspection layer cannot be resolved."""


def _drawing_or_error(db: Session, drawing_id: int) -> Drawing:
    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        raise DrawingNotFound(
            "drawing {drawing_id} not found".format(drawing_id=drawing_id),
            details={"drawing_id": drawing_id},
        )
    return drawing


def get_layer(
    db: Session, *, drawing_id: int, inspection_type: str
) -> DrawingInspectionLayer | None:
    drawing = _drawing_or_error(db, drawing_id)
    try:
        canonical = require_drawing_inspection_type(inspection_type)
    except ValueError as exc:
        raise InspectionLayerError(str(exc)) from exc
    return (
        db.query(DrawingInspectionLayer)
        .filter(
            DrawingInspectionLayer.project_id == int(drawing.project_id),
            DrawingInspectionLayer.drawing_id == int(drawing.id),
            DrawingInspectionLayer.inspection_type == canonical,
        )
        .first()
    )


def find_or_create_layer(
    db: Session, *, drawing_id: int, inspection_type: str
) -> DrawingInspectionLayer:
    """Return the unique layer for this drawing and type.

    ``project_id`` always comes from the drawing row. Concurrent creates
    collide on ``uq_drawing_inspection_layers_project_drawing_type`` and
    retry the lookup.
    """
    drawing = _drawing_or_error(db, drawing_id)
    try:
        canonical = require_drawing_inspection_type(inspection_type)
    except ValueError as exc:
        raise InspectionLayerError(str(exc)) from exc

    existing = (
        db.query(DrawingInspectionLayer)
        .filter(
            DrawingInspectionLayer.project_id == int(drawing.project_id),
            DrawingInspectionLayer.drawing_id == int(drawing.id),
            DrawingInspectionLayer.inspection_type == canonical,
        )
        .first()
    )
    if existing is not None:
        return existing

    layer = DrawingInspectionLayer(
        project_id=int(drawing.project_id),
        drawing_id=int(drawing.id),
        inspection_type=canonical,
    )
    try:
        with db.begin_nested():
            db.add(layer)
            db.flush()
        return layer
    except IntegrityError:
        db.expire_all()
        raced = (
            db.query(DrawingInspectionLayer)
            .filter(
                DrawingInspectionLayer.project_id == int(drawing.project_id),
                DrawingInspectionLayer.drawing_id == int(drawing.id),
                DrawingInspectionLayer.inspection_type == canonical,
            )
            .first()
        )
        if raced is None:
            raise InspectionLayerError("could not create inspection layer")
        return raced
