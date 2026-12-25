"""
Async job worker for JobQueue.

Polls for pending jobs and dispatches to type-specific handlers.
Run as a separate process: python -m services.job_worker
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from services.job_lease import (
    JOB_HEARTBEAT_INTERVAL_SECONDS,
    JOB_PROCESSING_LEASE,
    processing_lease_expired,
)
from typing import Any, cast

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from database import SessionLocal
from errors import AppError, job_failure_fields
from models.models import JobQueue
from observability.logging_config import configure_logging
from observability.workflow_logging import log_job_status_transition
from services.job_input_data import coerce_job_int
from services.drawing_render_jobs import (
    DRAWING_RENDER_JOB_TYPE,
    process_drawing_render_job,
)
from services.drawing_index_jobs import (
    JOB_TYPE as DRAWING_INDEX_JOB_TYPE,
    process_drawing_index_job,
)
from services.inspection_matching_jobs import (
    JOB_TYPE_INSPECTION_MATCH,
    finalize_inspection_run_for_job_failure,
    process_inspection_match_job,
)
from services.procore_sync_scheduler import (
    PROCORE_INSPECTION_SYNC_JOB_TYPE,
    maybe_enqueue_scheduled_procore_syncs,
    process_procore_inspection_sync_job,
)

logger = logging.getLogger(__name__)


async def handle_job(job: JobQueue) -> None:
    """Dispatch job to the appropriate handler based on job_type."""
    # Compare Python str values — `job.job_type == ...` is typed as ColumnElement[bool] for ORM descriptors.
    job_type = cast(str, job.job_type)
    if job_type == DRAWING_RENDER_JOB_TYPE:
        input_data = cast(dict[str, Any] | None, job.input_data)
        drawing_id = input_data.get("drawing_id") if input_data else None
        if drawing_id is None:
            raise ValueError("drawing_render job missing input_data.drawing_id")
        resolved_drawing_id = coerce_job_int(drawing_id, "drawing_id")
        await process_drawing_render_job(resolved_drawing_id)
        return

    if job_type == DRAWING_INDEX_JOB_TYPE:
        input_data = cast(dict[str, Any] | None, job.input_data)
        drawing_id = input_data.get("drawing_id") if input_data else None
        if drawing_id is None:
            raise ValueError("drawing_index job missing input_data.drawing_id")
        await process_drawing_index_job(coerce_job_int(drawing_id, "drawing_id"))
        return

    if job_type == JOB_TYPE_INSPECTION_MATCH:
        input_data = cast(dict[str, Any] | None, job.input_data)
        if not input_data:
            raise ValueError("inspection_match job missing input_data")
        if input_data.get("project_id") is None:
            job_project_id = getattr(job, "project_id", None)
            if job_project_id is not None:
                input_data = {**input_data, "project_id": int(cast(int, job_project_id))}
        input_data = {**input_data, "job_id": int(cast(int, job.id))}
        await process_inspection_match_job(input_data)
        return

    if job_type == PROCORE_INSPECTION_SYNC_JOB_TYPE:
        input_data = cast(dict[str, Any] | None, job.input_data)
        if not input_data or input_data.get("company_id") is None or not input_data.get("procore_user_id"):
            raise ValueError("procore_inspection_sync job missing company_id or procore_user_id")
        await process_procore_inspection_sync_job(input_data)
        return

    raise ValueError(f"Unknown job_type: {job_type}")


def fail_expired_processing_jobs(db: Session) -> int:
    """Fail claims whose worker disappeared. The row can no longer block a retry."""
    cutoff = (datetime.now(timezone.utc) - JOB_PROCESSING_LEASE).replace(tzinfo=None)
    rows = db.execute(
        select(JobQueue).where(
            JobQueue.status == "processing",
            or_(JobQueue.started_at.is_(None), JobQueue.started_at <= cutoff),
        )
    ).scalars().all()
    expired = [job for job in rows if processing_lease_expired(job.started_at)]
    for job in expired:
        job_id = cast(int, job.id)
        job_type = cast(str, job.job_type)
        previous_status = cast(str | None, job.status)
        message = "Worker stopped before the job finished."
        _mark_job_failed(db, job_id, code="JOB_TIMEOUT", message=message, details={"reason": "lease_expired"})
        log_job_status_transition(
            project_id=cast(int, job.project_id),
            job_id=job_id,
            status="failed",
            previous_status=previous_status,
        )
        if job_type == JOB_TYPE_INSPECTION_MATCH:
            input_data = cast(dict[str, Any] | None, job.input_data)
            if input_data:
                finalize_inspection_run_for_job_failure(
                    input_data,
                    code="JOB_TIMEOUT",
                    message=message,
                    details={"reason": "lease_expired"},
                )
    return len(expired)


def _claim_pending_job(db: Session) -> JobQueue | None:
    """Atomically claim the oldest pending job. Returns None if none available."""
    result = db.execute(
        select(JobQueue)
        .where(JobQueue.status == "pending")
        .order_by(JobQueue.id.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    job = result.scalars().first()
    if not job:
        return None

    previous_status = cast(str | None, job.status)
    job.status = "processing"  # type: ignore[assignment]
    job.started_at = datetime.now(timezone.utc)  # type: ignore[assignment]
    db.commit()
    db.refresh(job)
    log_job_status_transition(
        project_id=cast(int, job.project_id),
        job_id=cast(int, job.id),
        status=cast(str | None, job.status),
        previous_status=cast(str | None, previous_status),
    )
    return job


def _heartbeat_processing_job(job_id: int) -> None:
    db = SessionLocal()
    try:
        db.query(JobQueue).filter(
            JobQueue.id == job_id,
            JobQueue.status == "processing",
        ).update({"started_at": datetime.now(timezone.utc)})
        db.commit()
    finally:
        db.close()


async def _heartbeat_loop(job_id: int) -> None:
    while True:
        await asyncio.sleep(JOB_HEARTBEAT_INTERVAL_SECONDS)
        try:
            _heartbeat_processing_job(job_id)
        except Exception:
            logger.exception("Job %s heartbeat failed", job_id)


def _mark_job_completed(db: Session, job_id: int) -> bool:
    updated = (
        db.query(JobQueue)
        .filter(JobQueue.id == job_id, JobQueue.status == "processing")
        .update({"status": "completed", "completed_at": datetime.now(timezone.utc)})
    )
    db.commit()
    return bool(updated)


def _mark_job_failed(
    db: Session,
    job_id: int,
    *,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> bool:
    updated = (
        db.query(JobQueue)
        .filter(JobQueue.id == job_id, JobQueue.status == "processing")
        .update(
            {
                "status": "failed",
                "completed_at": datetime.now(timezone.utc),
                "error_message": message,
                "error_code": code,
                "error_details": details or {},
            }
        )
    )
    db.commit()
    return bool(updated)


async def process_one_job() -> bool:
    """Claim and process one pending job. Returns True if a job was processed."""
    db = SessionLocal()
    try:
        fail_expired_processing_jobs(db)
        job = _claim_pending_job(db)
        if not job:
            return False

        job_id = cast(int, job.id)
        job_type = cast(str, job.job_type)
        logger.info("Processing job %s (type=%s)", job_id, job_type)

        failed = False
        failure: dict[str, Any] | None = None
        previous_status = cast(str | None, job.status)
        heartbeat = asyncio.create_task(_heartbeat_loop(job_id))
        try:
            await handle_job(job)
            if _mark_job_completed(db, job_id):
                log_job_status_transition(
                    project_id=cast(int, job.project_id),
                    job_id=job_id,
                    status="completed",
                    previous_status=previous_status,
                )
                logger.info("Job %s completed", job_id)
            else:
                logger.warning(
                    "Job %s finished but was no longer processing; leaving the stored status unchanged",
                    job_id,
                )
        except AppError as exc:
            failed = True
            failure = job_failure_fields(exc)
            _mark_job_failed(
                db,
                job_id,
                code=str(failure["code"]),
                message=str(failure["message"]),
                details=cast(dict[str, Any] | None, failure.get("details")),
            )
            log_job_status_transition(
                project_id=cast(int, job.project_id),
                job_id=job_id,
                status="failed",
                previous_status=previous_status,
            )
            logger.warning(
                "job_failed",
                extra={
                    "code": failure["code"],
                    "job_id": job_id,
                    "job_type": job_type,
                    "project_id": cast(int, job.project_id),
                    "status": "failed",
                    "error_class": exc.__class__.__name__,
                    "internal_message": exc.message,
                },
            )
        except Exception as exc:
            failed = True
            failure = job_failure_fields(exc)
            logger.exception(
                "job_failed",
                extra={
                    "code": failure["code"],
                    "job_id": job_id,
                    "job_type": job_type,
                    "project_id": cast(int, job.project_id),
                    "status": "failed",
                    "error_class": exc.__class__.__name__,
                },
            )
            _mark_job_failed(
                db,
                job_id,
                code=str(failure["code"]),
                message=str(failure["message"]),
                details=cast(dict[str, Any] | None, failure.get("details")),
            )
            log_job_status_transition(
                project_id=cast(int, job.project_id),
                job_id=job_id,
                status="failed",
                previous_status=previous_status,
            )
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
            if failed and job_type == JOB_TYPE_INSPECTION_MATCH:
                input_data = cast(dict[str, Any] | None, job.input_data)
                if input_data and failure is not None:
                    finalize_inspection_run_for_job_failure(
                        input_data,
                        code=str(failure["code"]),
                        message=str(failure["message"]),
                        details=cast(dict[str, Any] | None, failure.get("details")),
                    )

        return True
    finally:
        db.close()


async def run_worker_loop(poll_interval_seconds: float = 2.0) -> None:
    """Poll for and process jobs until interrupted."""
    logger.info("Job worker started (poll_interval=%s)", poll_interval_seconds)
    last_schedule_check = 0.0
    schedule_check_interval = 60.0
    while True:
        try:
            now_mono = asyncio.get_running_loop().time()
            if now_mono - last_schedule_check >= schedule_check_interval:
                last_schedule_check = now_mono
                sched_db = SessionLocal()
                try:
                    enqueued = maybe_enqueue_scheduled_procore_syncs(sched_db)
                    if enqueued:
                        logger.info(
                            "Enqueued %s scheduled twice-daily Procore inspection sync job(s)",
                            len(enqueued),
                        )
                except Exception:
                    logger.exception("Scheduled Procore sync check failed")
                finally:
                    sched_db.close()

            processed = await process_one_job()
            if not processed:
                await asyncio.sleep(poll_interval_seconds)
        except asyncio.CancelledError:
            logger.info("Job worker stopped")
            raise
        except Exception:
            logger.exception("Worker loop error")
            await asyncio.sleep(poll_interval_seconds)


def main() -> None:
    import os

    configure_logging()
    from config import assert_production_ready

    assert_production_ready()
    poll = float(os.getenv("JOB_WORKER_POLL_SECONDS", "2"))
    asyncio.run(run_worker_loop(poll_interval_seconds=poll))


if __name__ == "__main__":
    main()
