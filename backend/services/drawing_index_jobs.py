"""
Master drawing index job queue.

Enqueues an index job after a drawing render. The index itself runs in
drawing_index_run. Those functions are re-exported here so existing
imports keep working.
"""

from __future__ import annotations

import logging
from typing import Optional, cast

from sqlalchemy.orm import Session

from ai.pipelines.master_drawing_region_builder import AUTO_INDEX_REGION_SOURCE
from config import settings
from models.models import Drawing, JobQueue, Project, UserCompany
from observability.workflow_logging import log_job_status_transition
from services.drawing_index_run import (
    INDEX_STATUS_PENDING_DOCUMENT_AI,
    INSPECTION_INDEXABLE_SOURCES,
    apply_stage_checks_after_digitize,
    clear_document_ai_pending,
    clear_drawing_index_artifacts,
    ensure_linked_attachment_ready_for_index,
    index_inspection_attachment_drawing_sync,
    index_linked_attachment_drawing_sync,
    index_linked_attachment_drawings_sync,
    is_auto_index_region,
    maybe_digitize_drawing_after_index,
    process_drawing_index_job,
    region_geometry_source,
    run_drawing_index_job,
    set_document_ai_pending,
)

logger = logging.getLogger(__name__)

JOB_TYPE = "drawing_index"

__all__ = [
    "AUTO_INDEX_REGION_SOURCE",
    "INDEX_STATUS_PENDING_DOCUMENT_AI",
    "INSPECTION_INDEXABLE_SOURCES",
    "JOB_TYPE",
    "apply_stage_checks_after_digitize",
    "clear_document_ai_pending",
    "clear_drawing_index_artifacts",
    "enqueue_drawing_index_job",
    "ensure_linked_attachment_ready_for_index",
    "index_inspection_attachment_drawing_sync",
    "index_linked_attachment_drawing_sync",
    "index_linked_attachment_drawings_sync",
    "is_auto_index_region",
    "maybe_digitize_drawing_after_index",
    "maybe_enqueue_drawing_index_job",
    "process_drawing_index_job",
    "region_geometry_source",
    "run_drawing_index_job",
    "set_document_ai_pending",
]


def _resolve_user_id_for_project(db: Session, project_id: int) -> int:
    project = db.query(Project).filter(Project.id == project_id).first()
    if project is None:
        raise ValueError(f"Project {project_id} not found")

    membership = (
        db.query(UserCompany)
        .filter(UserCompany.company_id == project.company_id)
        .first()
    )
    if membership is not None:
        return cast(int, membership.user_id)

    from services.storage import StorageService

    return StorageService(db).job_user_id_for_project(project_id)


def enqueue_drawing_index_job(
    db: Session,
    project_id: int,
    drawing_id: int,
    user_id: Optional[int] = None,
) -> JobQueue:
    """Enqueue a master drawing index job."""
    if not settings.drawing_index_enabled:
        raise ValueError("Drawing index is disabled (DRAWING_INDEX_ENABLED=false)")

    if user_id is None:
        user_id = _resolve_user_id_for_project(db, project_id)

    project = db.query(Project).filter(Project.id == project_id).first()
    if project is None:
        raise ValueError(f"Project {project_id} not found")

    drawing = (
        db.query(Drawing)
        .filter(Drawing.id == drawing_id, Drawing.project_id == project_id)
        .first()
    )
    if drawing is None:
        raise ValueError(
            f"Drawing {drawing_id} not found for project {project_id}; cannot enqueue index job"
        )

    previous_status = None
    job = JobQueue(
        user_id=user_id,
        company_id=project.company_id,
        project_id=project_id,
        job_type=JOB_TYPE,
        status="pending",
        input_data={"drawing_id": int(drawing_id)},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    log_job_status_transition(
        project_id=project_id,
        job_id=cast(int, job.id),
        status=cast(str | None, job.status),
        previous_status=previous_status,
    )
    return job


def maybe_enqueue_drawing_index_job(
    db: Session,
    project_id: int,
    drawing_id: int,
    user_id: Optional[int] = None,
) -> JobQueue | None:
    """Enqueue an index job when indexing is enabled. A failure does not fail the render."""
    if not settings.drawing_index_enabled:
        return None

    try:
        return enqueue_drawing_index_job(
            db,
            project_id=project_id,
            drawing_id=drawing_id,
            user_id=user_id,
        )
    except Exception:
        logger.exception(
            "drawing_index_enqueue_failed",
            extra={"project_id": project_id, "drawing_id": drawing_id},
        )
        return None
