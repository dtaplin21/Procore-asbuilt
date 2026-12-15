"""Twice-daily scheduled Procore inspection AI sync job integration.

Checks active Procore connections every poll cycle (throttled in the worker)
and enqueues a ``procore_inspection_sync`` job whenever a connected company
has not been synced within ``PROCORE_SYNC_INTERVAL_HOURS`` (default 12 hours).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, cast

from sqlalchemy import func
from sqlalchemy.orm import Session

from ai.agents.procore_inspection_agent import run_procore_inspection_agent_sync
from config import settings
from database import SessionLocal
from models.models import Company, JobQueue, ProcoreConnection, Project, User, UserCompany
from models.procore_inspection_link import ProcoreAccountInspection
from observability.workflow_logging import log_job_status_transition

logger = logging.getLogger(__name__)

PROCORE_INSPECTION_SYNC_JOB_TYPE = "procore_inspection_sync"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_job_user_id(db: Session, company_id: int) -> Optional[int]:
    uc = db.query(UserCompany).filter(UserCompany.company_id == company_id).first()
    if uc is not None:
        return cast(int, uc.user_id)
    user = db.query(User).order_by(User.id.asc()).first()
    return cast(int, user.id) if user is not None else None


def _resolve_job_project_id(db: Session, company_id: int) -> Optional[int]:
    proj = db.query(Project).filter(Project.company_id == company_id).order_by(Project.id.asc()).first()
    return cast(int, proj.id) if proj is not None else None


def _has_active_sync_job(db: Session, company_id: int) -> bool:
    existing = (
        db.query(JobQueue)
        .filter(
            JobQueue.company_id == company_id,
            JobQueue.job_type == PROCORE_INSPECTION_SYNC_JOB_TYPE,
            JobQueue.status.in_(("pending", "processing")),
        )
        .first()
    )
    return existing is not None


def _last_sync_timestamp(db: Session, company_id: int) -> Optional[datetime]:
    latest_job_dt = (
        db.query(func.max(JobQueue.completed_at))
        .filter(
            JobQueue.company_id == company_id,
            JobQueue.job_type == PROCORE_INSPECTION_SYNC_JOB_TYPE,
            JobQueue.status == "completed",
        )
        .scalar()
    )
    latest_cache_dt = (
        db.query(func.max(ProcoreAccountInspection.synced_at))
        .filter(ProcoreAccountInspection.company_id == company_id)
        .scalar()
    )
    candidates = [dt for dt in (_as_utc(latest_job_dt), _as_utc(latest_cache_dt)) if dt is not None]
    return max(candidates) if candidates else None


def enqueue_procore_inspection_sync_job(
    db: Session,
    *,
    company_id: int,
    procore_user_id: str,
    project_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> Optional[JobQueue]:
    """Enqueue a Procore inspection AI sync job unless one is already active for this company."""
    if _has_active_sync_job(db, company_id):
        return None

    resolved_user_id = user_id if user_id is not None else _resolve_job_user_id(db, company_id)
    if resolved_user_id is None:
        raise RuntimeError(
            f"Cannot enqueue Procore inspection sync for company {company_id}: no user row exists"
        )

    resolved_project_id = project_id if project_id is not None else _resolve_job_project_id(db, company_id)

    job = JobQueue(
        user_id=resolved_user_id,
        company_id=company_id,
        project_id=resolved_project_id,
        job_type=PROCORE_INSPECTION_SYNC_JOB_TYPE,
        status="pending",
        input_data={
            "company_id": int(company_id),
            "procore_user_id": str(procore_user_id),
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    log_job_status_transition(
        project_id=resolved_project_id or 0,
        job_id=cast(int, job.id),
        status="pending",
        previous_status=None,
    )
    return job


def try_enqueue_procore_inspection_sync(
    db: Session,
    *,
    company_id: int,
    procore_user_id: str,
    project_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> Optional[JobQueue]:
    """
    Enqueue Procore inspection sync as a non-blocking side effect.

    On hard failure: log ``side_effect_failed`` and set connection
    ``sync_status=enqueue_failed`` so the UI can offer Sync Now.
    Returns ``None`` when enqueue fails or a job is already active.
    """
    from observability.side_effects import run_side_effect
    from services.procore_connection_store import mark_connection_sync_status

    def _enqueue() -> Optional[JobQueue]:
        return enqueue_procore_inspection_sync_job(
            db,
            company_id=int(company_id),
            procore_user_id=str(procore_user_id),
            project_id=project_id,
            user_id=user_id,
        )

    job = run_side_effect(
        "PROCORE_SYNC_ENQUEUE_FAILED",
        _enqueue,
        company_id=int(company_id),
        procore_user_id=str(procore_user_id),
    )

    if job is not None:
        mark_connection_sync_status(
            db,
            company_id=int(company_id),
            procore_user_id=str(procore_user_id),
            sync_status="syncing",
            sync_error_message=None,
        )
        return job

    # Soft skip (already active) vs hard failure (exception → None from run_side_effect).
    if _has_active_sync_job(db, int(company_id)):
        mark_connection_sync_status(
            db,
            company_id=int(company_id),
            procore_user_id=str(procore_user_id),
            sync_status="syncing",
            sync_error_message=None,
        )
        return None

    mark_connection_sync_status(
        db,
        company_id=int(company_id),
        procore_user_id=str(procore_user_id),
        sync_status="enqueue_failed",
        sync_error_message="Procore sync could not be queued. Tap Sync Now to retry.",
    )
    return None


def maybe_enqueue_scheduled_procore_syncs(
    db: Session,
    *,
    interval_hours: Optional[float] = None,
    now: Optional[datetime] = None,
) -> list[JobQueue]:
    """Enqueue sync jobs for any active Procore company due for its twice-daily scan."""
    hours = float(interval_hours if interval_hours is not None else settings.procore_sync_interval_hours)
    current = _as_utc(now) or _utcnow()
    threshold = timedelta(hours=hours)

    connections = (
        db.query(ProcoreConnection)
        .filter(
            ProcoreConnection.is_active.is_(True),
            ProcoreConnection.revoked_at.is_(None),
        )
        .order_by(ProcoreConnection.updated_at.desc())
        .all()
    )

    seen_companies: set[int] = set()
    enqueued: list[JobQueue] = []

    for conn in connections:
        company_id = cast(int, conn.company_id)
        if company_id in seen_companies:
            continue
        seen_companies.add(company_id)

        last_sync = _last_sync_timestamp(db, company_id)
        if last_sync is not None and (current - last_sync) < threshold:
            continue

        job = enqueue_procore_inspection_sync_job(
            db,
            company_id=company_id,
            procore_user_id=cast(str, conn.procore_user_id),
        )
        if job is not None:
            enqueued.append(job)

    return enqueued


async def process_procore_inspection_sync_job(input_data: dict[str, Any]) -> dict[str, Any]:
    """Worker handler for ``procore_inspection_sync`` jobs."""
    company_id = int(input_data["company_id"])
    procore_user_id = str(input_data["procore_user_id"])

    db = SessionLocal()
    try:
        company = db.get(Company, company_id)
        procore_company_id = (
            cast(Optional[str], company.procore_company_id) if company is not None else None
        )
        result = await run_procore_inspection_agent_sync(
            db,
            company_id=company_id,
            user_id=procore_user_id,
            procore_company_id=procore_company_id,
        )
        logger.info(
            "Procore inspection AI sync complete for company %s: scanned=%s synced=%s matched=%s unmatched=%s",
            company_id,
            result["projects_scanned"],
            result["inspections_synced"],
            result["links_matched"],
            result["links_unmatched"],
        )
        return result
    finally:
        db.close()
