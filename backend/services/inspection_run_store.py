"""Inspection runs, their results, and the overlays that belong to a run.

StorageService delegates here. Listing and status updates stay the same for
routes and the job worker.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set, cast

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.drawing_overlay import DrawingOverlay
from models.inspection_run import InspectionRun
from models.models import Drawing, EvidenceRecord, Finding, InspectionResult


def create_inspection_run(
    db: Session,
    project_id: int,
    master_drawing_id: int,
    evidence_id: Optional[int] = None,
    inspection_type: Optional[str] = None,
    *,
    idempotency_key: Optional[str] = None,
) -> InspectionRun:
    del idempotency_key
    run = InspectionRun(
        project_id=project_id,
        master_drawing_id=master_drawing_id,
        evidence_id=evidence_id,
        inspection_type=inspection_type,
        status="queued",
    )
    db.add(run)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(run)
    return run


def get_inspection_run(db: Session, project_id: int, run_id: int) -> Optional[InspectionRun]:
    return (
        db.query(InspectionRun)
        .filter(InspectionRun.project_id == project_id, InspectionRun.id == run_id)
        .first()
    )


def list_inspection_runs(
    db: Session,
    project_id: int,
    *,
    master_drawing_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[List[InspectionRun], int]:
    query = db.query(InspectionRun).filter(InspectionRun.project_id == project_id)
    if master_drawing_id is not None:
        query = query.filter(InspectionRun.master_drawing_id == master_drawing_id)
    if status is not None:
        query = query.filter(InspectionRun.status == status)
    ordered = query.order_by(InspectionRun.created_at.desc(), InspectionRun.id.desc())
    total = ordered.count()
    items = ordered.limit(limit).offset(offset).all()
    return items, total


def update_inspection_run_status(
    db: Session,
    run_id: int,
    status: str,
    *,
    started_at: Optional[Any] = None,
    completed_at: Optional[Any] = None,
    error_message: Optional[str] = None,
    clear_error_message: bool = False,
    inspection_type: Optional[str] = None,
) -> Optional[InspectionRun]:
    run = db.query(InspectionRun).filter(InspectionRun.id == run_id).first()
    if run is None:
        return None
    setattr(run, "status", status)
    if started_at is not None:
        setattr(run, "started_at", started_at)
    if completed_at is not None:
        setattr(run, "completed_at", completed_at)
    if clear_error_message:
        setattr(run, "error_message", None)
    elif error_message is not None:
        setattr(run, "error_message", error_message)
    if inspection_type is not None:
        setattr(run, "inspection_type", inspection_type)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(run)
    return run


def create_inspection_result(
    db: Session,
    run_id: int,
    outcome: str,
    notes: Optional[str] = None,
    *,
    idempotency_key: Optional[str] = None,
    source: str = "human",
) -> InspectionResult:
    del idempotency_key
    result = InspectionResult(
        inspection_run_id=run_id,
        outcome=outcome,
        notes=notes,
        source=source if source in ("human", "model", "procore") else "human",
    )
    db.add(result)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(result)
    return result


def create_drawing_overlay(
    db: Session,
    master_drawing_id: int,
    geometry: Dict[str, Any],
    status: str,
    meta: Optional[Dict[str, Any]] = None,
    *,
    inspection_run_id: int,
    label: Optional[str] = None,
    severity: Optional[str] = None,
    confidence_label: Optional[str] = None,
    inspection_date: Optional[Any] = None,
    tags_json: Optional[Dict[str, Any]] = None,
    idempotency_key: Optional[str] = None,
) -> DrawingOverlay:
    del idempotency_key
    overlay = DrawingOverlay(
        master_drawing_id=master_drawing_id,
        inspection_run_id=inspection_run_id,
        geometry=geometry,
        status=status,
        meta=meta,
        label=label,
        severity=severity,
        confidence_label=confidence_label,
        inspection_date=inspection_date,
        tags_json=tags_json,
    )
    db.add(overlay)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(overlay)
    return overlay


def list_drawing_overlays(
    db: Session,
    master_drawing_id: int,
    *,
    inspection_run_id: Optional[int] = None,
) -> List[DrawingOverlay]:
    query = db.query(DrawingOverlay).filter(DrawingOverlay.master_drawing_id == master_drawing_id)
    if inspection_run_id is not None:
        query = query.filter(DrawingOverlay.inspection_run_id == inspection_run_id)
    return query.order_by(DrawingOverlay.created_at.desc(), DrawingOverlay.id.desc()).all()


def list_overlays_for_inspection_run(db: Session, inspection_run_id: int) -> List[DrawingOverlay]:
    return (
        db.query(DrawingOverlay)
        .filter(DrawingOverlay.inspection_run_id == inspection_run_id)
        .order_by(DrawingOverlay.created_at.desc(), DrawingOverlay.id.desc())
        .all()
    )


def list_findings_for_inspection_run(
    db: Session,
    inspection_run_id: int,
    *,
    overlays: Optional[Sequence[DrawingOverlay]] = None,
) -> List[Finding]:
    overlay_records = (
        list(overlays)
        if overlays is not None
        else list_overlays_for_inspection_run(db, inspection_run_id)
    )
    finding_ids: Set[int] = set()
    for overlay in overlay_records:
        meta = getattr(overlay, "meta", None)
        if not isinstance(meta, dict):
            continue
        candidate = meta.get("finding_id")
        if isinstance(candidate, int):
            finding_ids.add(candidate)
            continue
        if candidate is None:
            continue
        try:
            finding_ids.add(int(candidate))
        except (TypeError, ValueError):
            continue
    if not finding_ids:
        return []
    return (
        db.query(Finding)
        .filter(Finding.id.in_(finding_ids))
        .order_by(Finding.created_at.desc(), Finding.id.desc())
        .all()
    )


def get_inspection_run_with_details(
    db: Session,
    project_id: int,
    inspection_run_id: int,
) -> Optional[Dict[str, Any]]:
    from services.evidence_store import get_evidence_record
    from services.project_store import get_project

    run = get_inspection_run(db, project_id, inspection_run_id)
    if run is None:
        return None
    project = get_project(db, project_id)
    if project is None:
        return None
    master_drawing = db.query(Drawing).filter(Drawing.id == cast(int, run.master_drawing_id)).first()
    if master_drawing is None:
        return None
    evidence: Optional[EvidenceRecord] = None
    if getattr(run, "evidence_id", None) is not None:
        evidence = get_evidence_record(db, project_id, cast(int, run.evidence_id))
    inspection_result = (
        db.query(InspectionResult)
        .filter(InspectionResult.inspection_run_id == cast(int, run.id))
        .order_by(InspectionResult.created_at.desc())
        .first()
    )
    overlays = list_overlays_for_inspection_run(db, cast(int, run.id))
    findings = list_findings_for_inspection_run(db, cast(int, run.id), overlays=overlays)
    return {
        "run": run,
        "project": project,
        "master_drawing": master_drawing,
        "evidence": evidence,
        "inspection_result": inspection_result,
        "overlays": overlays,
        "findings": findings,
    }
