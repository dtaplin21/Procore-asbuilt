"""Human pass or fail reviews on an inspection run.

StorageService delegates here. A review must name a run in the project.
A region or overlay, when given, must belong to that run's master drawing,
and an overlay must belong to the same run.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Literal, Optional, cast

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.models import DrawingInspectionReview, DrawingOverlay, DrawingRegion, InspectionRun
from services.inspection_run_store import get_inspection_run


def _errors():
    import errors

    return errors


def create_drawing_inspection_review(
    db: Session,
    *,
    project_id: int,
    outcome: Literal["passed", "failed"],
    inspection_run_id: int,
    region_id: Optional[int] = None,
    overlay_id: Optional[int] = None,
    notes: Optional[str] = None,
    reviewer_user_id: Optional[int] = None,
) -> DrawingInspectionReview:
    run = get_inspection_run(db, project_id, inspection_run_id)
    if run is None:
        raise _errors().InspectionRunNotFound(
            "Inspection run not found for this project",
            details={"inspection_run_id": inspection_run_id, "project_id": project_id},
        )
    master_drawing_id = cast(int, run.master_drawing_id)

    if region_id is not None:
        region = db.query(DrawingRegion).filter(DrawingRegion.id == region_id).first()
        if region is None:
            raise _errors().NotFound("Drawing region not found", details={"region_id": region_id})
        if cast(int, region.master_drawing_id) != master_drawing_id:
            raise _errors().BadRequest("Region does not belong to this review's master drawing")

    if overlay_id is not None:
        overlay = db.query(DrawingOverlay).filter(DrawingOverlay.id == overlay_id).first()
        if overlay is None:
            raise _errors().NotFound("Drawing overlay not found", details={"overlay_id": overlay_id})
        if cast(int, overlay.master_drawing_id) != master_drawing_id:
            raise _errors().BadRequest("Overlay does not belong to this review's master drawing")
        if cast(int, overlay.inspection_run_id) != inspection_run_id:
            raise _errors().BadRequest("Overlay does not belong to this inspection run")

    now = datetime.now(timezone.utc)
    status = "passed" if outcome == "passed" else "failed"
    passed_at = now if outcome == "passed" else None

    row = DrawingInspectionReview(
        inspection_run_id=inspection_run_id,
        overlay_id=overlay_id,
        region_id=region_id,
        status=status,
        reviewer_user_id=reviewer_user_id,
        notes=notes,
        passed_at=passed_at,
    )
    db.add(row)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(row)
    return row


def list_drawing_inspection_reviews(
    db: Session,
    *,
    project_id: int,
    inspection_run_id: int,
) -> List[DrawingInspectionReview]:
    return (
        db.query(DrawingInspectionReview)
        .join(
            InspectionRun,
            DrawingInspectionReview.inspection_run_id == InspectionRun.id,
        )
        .filter(
            InspectionRun.id == inspection_run_id,
            InspectionRun.project_id == project_id,
        )
        .order_by(DrawingInspectionReview.id.desc())
        .all()
    )
