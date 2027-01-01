"""Inspection run reindex/rematch/reprocess endpoints. Documents stay stored."""

from __future__ import annotations

from typing import cast

from sqlalchemy.orm import Session

from models.inspection_run import InspectionRun
from errors import BadRequest, InspectionRunNotFound, NotFound
from services.storage import StorageService


def _load_run_context(
    db: Session,
    *,
    project_id: int,
    run_id: int,
) -> tuple[InspectionRun, int, int]:
    storage = StorageService(db)
    run = storage.get_inspection_run(project_id, run_id)
    if run is None:
        raise InspectionRunNotFound(
            "Inspection run not found",
            details={"inspection_run_id": run_id, "project_id": project_id},
        )

    evidence_id = cast(int | None, run.evidence_id)
    master_drawing_id = cast(int | None, run.master_drawing_id)
    if evidence_id is None:
        raise BadRequest("Inspection run has no evidence file uploaded yet")
    if master_drawing_id is None:
        raise BadRequest("Inspection run has no master drawing")

    evidence = storage.get_evidence_record(project_id, evidence_id)
    if evidence is None:
        raise NotFound("Evidence not found", details={"evidence_id": evidence_id})

    return run, evidence_id, master_drawing_id


def reindex_inspection_run(
    db: Session,
    *,
    project_id: int,
    run_id: int,
) -> tuple[int, int]:
    """Inspection documents stay stored. AI indexing is not re-run."""
    _load_run_context(db, project_id=project_id, run_id=run_id)
    return run_id, 0


def rematch_inspection_run(
    db: Session,
    *,
    project_id: int,
    run_id: int,
) -> tuple[int, int]:
    """Inspections are no longer placed on master drawings."""
    _load_run_context(db, project_id=project_id, run_id=run_id)
    return run_id, 0


def reprocess_inspection_run(
    db: Session,
    *,
    project_id: int,
    run_id: int,
) -> tuple[int, int]:
    """Inspection documents stay stored. AI analysis is not re-run."""
    _load_run_context(db, project_id=project_id, run_id=run_id)
    return run_id, 0
