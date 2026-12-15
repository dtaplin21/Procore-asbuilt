"""Inspection matching job.

Uses the Inspection Location Agent to resolve evidence on master drawings.
Internal confidence/score values never leave the backend.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional, cast

from sqlalchemy.orm import Session

from errors import public_error_message, stored_failure

from ai.agents.inspection_location_agent import InspectionLocationAgent
from models.drawing_overlay import DrawingOverlay
from models.inspection_run import InspectionRun
from models.models import (
    Drawing,
    EvidenceDrawingLink,
    EvidenceRecord,
    JobQueue,
    Project,
    User,
    UserCompany,
)
from services.inspection_match_persistence import (
    AgentMatchResult,
    MatchStatus,
    persist_inspection_match_overlay,
    resolve_inspection_run_id,
)
from services.master_drawing_index_readiness import get_master_drawing_index_readiness
from services.storage import StorageService
from observability.location_match_logging import (
    log_inspection_investigation_complete,
    log_inspection_match_persisted,
    log_inspection_match_result,
    log_inspection_match_started,
    log_inspection_upload_match_summary,
)

logger = logging.getLogger(__name__)

JOB_TYPE_INSPECTION_MATCH = "inspection_match"
DEFERRED_MATCH_META_KEY = "deferredInspectionMatch"


@dataclass(frozen=True)
class InspectionMatchRecord:
    match_status: MatchStatus
    bbox: tuple[float, float, float, float] | None = None
    reason: str | None = None


def load_inspection_match_status(
    session: Session,
    inspection_id: str,
    *,
    inspection_run_id: int | None = None,
) -> InspectionMatchRecord | None:
    """Load frontend-safe match status from the latest overlay for an inspection."""
    run_id = resolve_inspection_run_id(
        session,
        inspection_id,
        inspection_run_id=inspection_run_id,
    )
    if run_id is None:
        return None

    overlay = (
        session.query(DrawingOverlay)
        .filter(DrawingOverlay.inspection_run_id == run_id)
        .order_by(DrawingOverlay.id.desc())
        .first()
    )
    if overlay is None:
        return InspectionMatchRecord(match_status="no_match")

    meta = overlay.meta if isinstance(overlay.meta, dict) else {}
    raw_status = meta.get("match_status", "needs_review")
    status: MatchStatus = (
        raw_status
        if raw_status
        in ("matched", "needs_review", "no_match", "index_pending", "insufficient")
        else "needs_review"
    )
    reason: str | None = None
    if status == "insufficient":
        raw_reason = meta.get("insufficient_reason")
        if isinstance(raw_reason, str) and raw_reason.strip():
            reason = raw_reason.strip()

    bbox: tuple[float, float, float, float] | None = None
    if status == "matched" and isinstance(overlay.geometry, dict):
        geometry = cast(dict[str, Any], overlay.geometry)
        if geometry.get("type") == "rect":
            try:
                bbox = (
                    float(geometry["x"]),
                    float(geometry["y"]),
                    float(geometry["width"]),
                    float(geometry["height"]),
                )
            except (KeyError, TypeError, ValueError):
                bbox = None

    return InspectionMatchRecord(match_status=status, bbox=bbox, reason=reason)


def _resolve_user_id_for_project(db: Session, project_id: int) -> int:
    project = db.query(Project).filter(Project.id == project_id).first()
    if project is None:
        raise ValueError(f"Project {project_id} not found")

    uc = (
        db.query(UserCompany)
        .filter(UserCompany.company_id == project.company_id)
        .first()
    )
    if uc is not None:
        return cast(int, uc.user_id)

    from services.storage import StorageService

    return StorageService(db).job_user_id_for_project(project_id)


def _parse_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def enqueue_inspection_match_job(
    db: Session,
    *,
    project_id: int,
    inspection_id: str,
    drawing_id: str | int,
    page: int,
    user_id: Optional[int] = None,
    inspection_run_id: Optional[int] = None,
    force_investigate: bool = False,
    index_only: bool = False,
    match_only: bool = False,
    chain_match: bool = False,
) -> JobQueue:
    if user_id is None:
        user_id = _resolve_user_id_for_project(db, project_id)

    project = db.query(Project).filter(Project.id == project_id).first()
    if project is None:
        raise ValueError(f"Project {project_id} not found")

    input_data: dict[str, Any] = {
        "inspection_id": str(inspection_id),
        "drawing_id": str(drawing_id),
        "page": int(page),
        "project_id": int(project_id),
    }
    if inspection_run_id is not None:
        input_data["inspection_run_id"] = int(inspection_run_id)
    if force_investigate:
        input_data["force_investigate"] = True
    if index_only:
        input_data["index_only"] = True
    if match_only:
        input_data["match_only"] = True
    if chain_match:
        input_data["chain_match"] = True

    job = JobQueue(
        user_id=user_id,
        company_id=project.company_id,
        project_id=project_id,
        job_type=JOB_TYPE_INSPECTION_MATCH,
        status="pending",
        input_data=input_data,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def maybe_enqueue_inspection_match_job(
    db: Session,
    *,
    project_id: int | None,
    inspection_id: str | None,
    master_drawing_id: int | str | None,
    page: int = 1,
    user_id: Optional[int] = None,
    inspection_run_id: Optional[int] = None,
) -> JobQueue | None:
    """Enqueue clue-based matching when project, inspection, and master drawing are known."""
    if project_id is None or not inspection_id or master_drawing_id is None:
        return None

    safe_page = page if page >= 1 else 1

    try:
        return enqueue_inspection_match_job(
            db,
            project_id=project_id,
            inspection_id=str(inspection_id),
            drawing_id=master_drawing_id,
            page=safe_page,
            user_id=user_id,
            inspection_run_id=inspection_run_id,
        )
    except Exception:
        logger.exception(
            "inspection_match_enqueue_failed",
            extra={
                "project_id": project_id,
                "inspection_id": inspection_id,
                "master_drawing_id": master_drawing_id,
                "page": safe_page,
            },
        )
        return None


def _defer_inspection_match(
    session: Session,
    *,
    evidence_id: int,
    project_id: int,
    inspection_id: str,
    master_drawing_id: int | str,
    page: int,
    inspection_run_id: int | None,
) -> None:
    evidence = session.query(EvidenceRecord).filter(EvidenceRecord.id == evidence_id).first()
    if evidence is not None:
        meta_raw = getattr(evidence, "meta", None)
        meta = dict(meta_raw) if isinstance(meta_raw, dict) else {}
        meta[DEFERRED_MATCH_META_KEY] = {
            "project_id": project_id,
            "master_drawing_id": int(master_drawing_id),
            "page": page,
            "inspection_run_id": inspection_run_id,
        }
        evidence.meta = meta  # type: ignore[assignment]
        session.flush()

    persist_inspection_match_overlay(
        session,
        inspection_id=inspection_id,
        drawing_id=master_drawing_id,
        status="index_pending",
        bbox=None,
        page=page,
        inspection_run_id=inspection_run_id,
    )


def maybe_enqueue_inspection_match_after_extraction(
    db: Session,
    *,
    evidence_id: int,
    project_id: int,
    inspection_id: str,
    master_drawing_id: int | str,
    page: int = 1,
    user_id: Optional[int] = None,
    inspection_run_id: Optional[int] = None,
) -> JobQueue | None:
    """Enqueue clue matching when the master index is ready; otherwise defer."""
    readiness = get_master_drawing_index_readiness(db, int(master_drawing_id))
    if not readiness.is_ready_for_matching:
        _defer_inspection_match(
            db,
            evidence_id=evidence_id,
            project_id=project_id,
            inspection_id=inspection_id,
            master_drawing_id=master_drawing_id,
            page=page,
            inspection_run_id=inspection_run_id,
        )
        defer_extra: dict[str, object] = {
            "evidence_id": evidence_id,
            "master_drawing_id": master_drawing_id,
            "index_status": readiness.index_status,
            "region_count": readiness.region_count,
        }
        inv = readiness.sheet_line_inventory
        if inv is not None:
            defer_extra["sheet_line_inventory"] = inv.to_dict()
        logger.info(
            "inspection_match_deferred_until_index_ready",
            extra=defer_extra,
        )
        log_inspection_upload_match_summary(
            evidence_id=evidence_id,
            project_id=project_id,
            master_drawing_id=int(master_drawing_id),
            inspection_run_id=inspection_run_id or 0,
            master_index_ready=False,
            master_index_status=readiness.upload_response_status,
            match_deferred=True,
            index_status=readiness.index_status,
            region_count=readiness.region_count,
        )
        return None

    job = maybe_enqueue_inspection_match_job(
        db,
        project_id=project_id,
        inspection_id=inspection_id,
        master_drawing_id=master_drawing_id,
        page=page,
        user_id=user_id,
        inspection_run_id=inspection_run_id,
    )
    if job is not None and inspection_run_id is not None:
        log_inspection_upload_match_summary(
            evidence_id=evidence_id,
            project_id=project_id,
            master_drawing_id=int(master_drawing_id),
            inspection_run_id=inspection_run_id,
            master_index_ready=True,
            master_index_status=readiness.upload_response_status,
            match_job_id=int(cast(int, job.id)),
            match_deferred=False,
            index_status=readiness.index_status,
            region_count=readiness.region_count,
        )
    return job


def flush_deferred_inspection_matches_for_drawing(
    session: Session,
    drawing_id: int,
) -> int:
    """Enqueue match jobs that were deferred while this master drawing indexed."""
    runs = (
        session.query(InspectionRun)
        .filter(InspectionRun.master_drawing_id == drawing_id)
        .order_by(InspectionRun.id.asc())
        .all()
    )
    enqueued = 0
    for run in runs:
        evidence_id = getattr(run, "evidence_id", None)
        if evidence_id is None:
            continue

        evidence = session.query(EvidenceRecord).filter(EvidenceRecord.id == evidence_id).first()
        if evidence is None:
            continue

        meta_raw = getattr(evidence, "meta", None)
        if not isinstance(meta_raw, dict):
            continue

        deferred = meta_raw.get(DEFERRED_MATCH_META_KEY)
        if not isinstance(deferred, dict):
            continue

        project_id = _parse_optional_int(deferred.get("project_id"))
        if project_id is None:
            project_id = _parse_optional_int(getattr(run, "project_id", None))
        if project_id is None:
            continue

        page = _parse_optional_int(deferred.get("page")) or 1
        inspection_run_id = _parse_optional_int(deferred.get("inspection_run_id"))
        if inspection_run_id is None:
            inspection_run_id = cast(int, run.id)

        job = maybe_enqueue_inspection_match_job(
            session,
            project_id=project_id,
            inspection_id=str(evidence_id),
            master_drawing_id=drawing_id,
            page=page,
            inspection_run_id=inspection_run_id,
        )
        if job is None:
            continue

        meta = dict(meta_raw)
        meta.pop(DEFERRED_MATCH_META_KEY, None)
        evidence.meta = meta  # type: ignore[assignment]
        enqueued += 1

    if enqueued:
        session.commit()
    return enqueued


def flush_inspection_matches_for_linked_auxiliary_drawing(
    session: Session,
    auxiliary_drawing_id: int,
) -> int:
    """Re-enqueue inspection matches after an auxiliary install sheet finishes indexing."""
    drawing = session.get(Drawing, auxiliary_drawing_id)
    if drawing is None or cast(str, drawing.index_status) != "ready":
        return 0

    project_id = cast(int, drawing.project_id)
    project = session.get(Project, project_id)
    master_drawing_id = getattr(project, "master_drawing_id", None) if project else None
    if master_drawing_id is not None and int(master_drawing_id) == auxiliary_drawing_id:
        return 0

    links = (
        session.query(EvidenceDrawingLink)
        .filter(EvidenceDrawingLink.drawing_id == auxiliary_drawing_id)
        .all()
    )
    if not links:
        return 0

    enqueued = 0
    seen_runs: set[int] = set()

    for link in links:
        evidence_id = cast(int, link.evidence_id)
        runs = (
            session.query(InspectionRun)
            .filter(
                InspectionRun.project_id == project_id,
                InspectionRun.evidence_id == evidence_id,
            )
            .order_by(InspectionRun.id.desc())
            .all()
        )
        for run in runs:
            run_id = cast(int, run.id)
            if run_id in seen_runs:
                continue
            seen_runs.add(run_id)

            master_id = cast(int, run.master_drawing_id)
            readiness = get_master_drawing_index_readiness(session, master_id)
            if not readiness.is_ready_for_matching:
                continue

            job = maybe_enqueue_inspection_match_job(
                session,
                project_id=project_id,
                inspection_id=str(evidence_id),
                master_drawing_id=master_id,
                page=1,
                inspection_run_id=run_id,
            )
            if job is not None:
                enqueued += 1

    if enqueued:
        session.commit()
    return enqueued


def _pending_match_run_ids(session: Session, project_id: int, drawing_id: int) -> set[int]:
    jobs = (
        session.query(JobQueue)
        .filter(
            JobQueue.project_id == project_id,
            JobQueue.job_type == JOB_TYPE_INSPECTION_MATCH,
            JobQueue.status.in_(("pending", "processing")),
        )
        .all()
    )
    run_ids: set[int] = set()
    for job in jobs:
        payload = job.input_data if isinstance(job.input_data, dict) else {}
        payload_drawing = _parse_optional_int(payload.get("drawing_id"))
        if payload_drawing != drawing_id:
            continue
        run_id = _parse_optional_int(payload.get("inspection_run_id"))
        if run_id is not None:
            run_ids.add(run_id)
    return run_ids


def enqueue_rematch_after_master_reindex(session: Session, drawing_id: int) -> int:
    """Re-place inspection overlays after the master sheet index changes.

    Geometry from the previous index is hidden until these match jobs finish
    and stamp the overlay with the new ``indexed_at``.
    """
    drawing = session.get(Drawing, drawing_id)
    if drawing is None or cast(str, drawing.index_status) != "ready":
        return 0

    project_id = cast(int, drawing.project_id)
    overlays = (
        session.query(DrawingOverlay)
        .filter(DrawingOverlay.master_drawing_id == drawing_id)
        .all()
    )
    run_ids = {cast(int, overlay.inspection_run_id) for overlay in overlays}
    if not run_ids:
        return 0

    pending = _pending_match_run_ids(session, project_id, drawing_id)
    enqueued = 0
    for run_id in sorted(run_ids):
        if run_id in pending:
            continue
        run = session.get(InspectionRun, run_id)
        if run is None:
            continue
        evidence_id = getattr(run, "evidence_id", None)
        if evidence_id is None:
            continue
        try:
            enqueue_inspection_match_job(
                session,
                project_id=project_id,
                inspection_id=str(evidence_id),
                drawing_id=drawing_id,
                page=1,
                inspection_run_id=run_id,
                match_only=True,
            )
        except Exception:
            logger.exception(
                "inspection_rematch_after_reindex_failed",
                extra={"drawing_id": drawing_id, "inspection_run_id": run_id},
            )
            continue
        enqueued += 1
    return enqueued


def _bbox_from_agent_result(
    result: AgentMatchResult,
) -> tuple[float, float, float, float] | None:
    scope = result.scope
    if scope is not None:
        if (
            scope.type == "rect"
            and scope.x is not None
            and scope.y is not None
            and scope.width is not None
            and scope.height is not None
        ):
            return (
                scope.x,
                scope.y,
                scope.x + scope.width,
                scope.y + scope.height,
            )
        from ai.pipelines.scope_geometry import scope_path_points

        path = scope_path_points(scope)
        if path:
            xs = [point[0] for point in path]
            ys = [point[1] for point in path]
            return (min(xs), min(ys), max(xs), max(ys))

    return None


def _agent_result_for_logging(result: AgentMatchResult) -> SimpleNamespace:
    return SimpleNamespace(
        method=SimpleNamespace(value="inspection_location_agent"),
        confidence=float(result.fused_score or 0.0),
        bbox_fractional=_bbox_from_agent_result(result),
        page=result.page,
        region_id=result.region_id,
        notes=result.rationale,
    )


def _latest_overlay_id(
    session: Session,
    *,
    inspection_id: str,
    inspection_run_id: int | None,
) -> int | None:
    run_id = resolve_inspection_run_id(
        session,
        inspection_id,
        inspection_run_id=inspection_run_id,
    )
    if run_id is None:
        return None

    overlay = (
        session.query(DrawingOverlay)
        .filter(DrawingOverlay.inspection_run_id == run_id)
        .order_by(DrawingOverlay.id.desc())
        .first()
    )
    if overlay is None:
        return None
    return cast(int, overlay.id)


def finalize_inspection_run_for_job_failure(
    payload: dict[str, Any],
    error_message: str,
) -> None:
    """Mark the run failed using a fresh DB session (safe after ORM rollback)."""
    run_id = _parse_optional_int(payload.get("inspection_run_id"))
    if run_id is None:
        return

    from database import SessionLocal
    from services.inspection_run_progress import fail_run_progress

    stored = stored_failure("JOB_FAILED", error_message)
    fail_run_progress(run_id, public_error_message(stored) or "Job failed")

    db = SessionLocal()
    try:
        _finalize_inspection_run_after_match(
            db,
            inspection_run_id=run_id,
            match_status="no_match",
            error_message=stored,
        )
    finally:
        db.close()


def _investigation_failure_message(meta: dict[str, Any] | None) -> str | None:
    """Errors swallowed by the index stage. Empty means the index finished."""
    if not isinstance(meta, dict):
        return None
    raw = meta.get("pdf_investigation_errors")
    if not isinstance(raw, list):
        return None
    messages = [str(item).strip() for item in raw if str(item).strip()]
    if not messages:
        return None
    return "; ".join(messages)[:500]


def _finalize_inspection_run_after_index(
    session: Session,
    *,
    inspection_run_id: int | None,
    finish_progress: bool = True,
    error_message: str | None = None,
) -> None:
    """Close an index-only job.

    A finished index is ``indexed``. It is not ``complete``: placement did not
    run. Investigation errors are ``failed``.
    """
    if inspection_run_id is None:
        return
    storage = StorageService(session)
    now = datetime.now(timezone.utc)
    if error_message:
        stored = stored_failure("JOB_FAILED", error_message)
        storage.update_inspection_run_status(
            inspection_run_id,
            "failed",
            completed_at=now,
            error_message=stored,
        )
        if finish_progress:
            from services.inspection_run_progress import fail_run_progress

            fail_run_progress(inspection_run_id, public_error_message(stored) or "Job failed")
        return
    storage.update_inspection_run_status(
        inspection_run_id,
        "indexed",
        completed_at=now,
        clear_error_message=True,
    )
    if finish_progress:
        from services.inspection_run_progress import finish_run_progress

        finish_run_progress(inspection_run_id)


def _finalize_inspection_run_after_match(
    session: Session,
    *,
    inspection_run_id: int | None,
    match_status: MatchStatus,
    error_message: str | None = None,
) -> None:
    """Mark the inspection run complete/failed after the match worker finishes."""
    if inspection_run_id is None:
        return

    storage = StorageService(session)
    now = datetime.now(timezone.utc)

    if error_message is not None:
        storage.update_inspection_run_status(
            inspection_run_id,
            "failed",
            completed_at=now,
            error_message=stored_failure("JOB_FAILED", error_message),
        )
        return

    from services.inspection_run_progress import finish_run_progress

    if match_status == "index_pending":
        storage.update_inspection_run_status(
            inspection_run_id,
            "processing",
            clear_error_message=True,
        )
        return

    storage.update_inspection_run_status(
        inspection_run_id,
        "complete",
        completed_at=now,
        clear_error_message=True,
    )
    if match_status != "index_pending":
        finish_run_progress(inspection_run_id)


def run_inspection_match_job(payload: dict[str, Any], session: Session) -> MatchStatus:
    inspection_id = str(payload["inspection_id"])
    drawing_id = payload["drawing_id"]
    page = int(payload.get("page", 1))
    run_id_hint = _parse_optional_int(payload.get("inspection_run_id"))
    project_id = _parse_optional_int(payload.get("project_id"))
    job_id = _parse_optional_int(payload.get("job_id"))
    evidence_id = _parse_optional_int(inspection_id)
    master_drawing_id = _parse_optional_int(drawing_id)

    from services.inspection_run_progress import inspection_progress_scope

    index_only = bool(payload.get("index_only"))
    match_only = bool(payload.get("match_only"))
    try:
        with inspection_progress_scope(
            session,
            run_id=run_id_hint,
            job_id=job_id,
            index_only=index_only,
            match_only=match_only,
        ):
            return _run_inspection_match_job_body(
                session,
                inspection_id=inspection_id,
                drawing_id=drawing_id,
                page=page,
                run_id_hint=run_id_hint,
                project_id=project_id,
                job_id=job_id,
                evidence_id=evidence_id,
                master_drawing_id=master_drawing_id,
                force_investigate=bool(payload.get("force_investigate")),
                index_only=index_only,
                match_only=match_only,
                chain_match=bool(payload.get("chain_match")),
            )
    except Exception as exc:
        session.rollback()
        from services.inspection_placement_errors import InspectionPlacementError

        message = (
            exc.format_message()
            if isinstance(exc, InspectionPlacementError)
            else str(exc)
        )
        finalize_inspection_run_for_job_failure(payload, message)
        raise


def _run_inspection_match_job_body(
    session: Session,
    *,
    inspection_id: str,
    drawing_id: Any,
    page: int,
    run_id_hint: int | None,
    project_id: int | None,
    job_id: int | None,
    evidence_id: int | None,
    master_drawing_id: int | None,
    force_investigate: bool = False,
    index_only: bool = False,
    match_only: bool = False,
    chain_match: bool = False,
) -> MatchStatus:

    if index_only and match_only:
        raise ValueError("index_only and match_only are mutually exclusive")

    def _persist(**kwargs: Any) -> int | None:
        return persist_inspection_match_overlay(
            session=session,
            inspection_id=inspection_id,
            drawing_id=drawing_id,
            inspection_run_id=run_id_hint,
            **kwargs,
        )

    if evidence_id is None or master_drawing_id is None:
        overlay_id = _persist(status="needs_review", bbox=None, page=page)
        log_inspection_match_persisted(
            evidence_id=evidence_id or 0,
            master_drawing_id=master_drawing_id or 0,
            match_status="needs_review",
            overlay_id=overlay_id,
            bbox=None,
            page=page,
            inspection_run_id=run_id_hint,
        )
        status: MatchStatus = "needs_review"
        _finalize_inspection_run_after_match(
            session,
            inspection_run_id=run_id_hint,
            match_status=status,
        )
        return status

    if index_only:
        from ai.agents.evidence_dossier import index_evidence_attachments

        investigation_meta = index_evidence_attachments(
            session,
            evidence_id=evidence_id,
            force=force_investigate or True,
        )
        log_inspection_investigation_complete(
            evidence_id=evidence_id,
            master_drawing_id=master_drawing_id,
            investigation_meta=investigation_meta,
            inspection_run_id=run_id_hint,
        )
        session.flush()
        index_error = _investigation_failure_message(investigation_meta)
        if index_error:
            _finalize_inspection_run_after_index(
                session,
                inspection_run_id=run_id_hint,
                finish_progress=True,
                error_message=index_error,
            )
            return "no_match"
        if chain_match:
            from services.inspection_run_progress import get_inspection_progress

            progress = get_inspection_progress()
            if progress is not None:
                progress.mode = "match"  # type: ignore[misc]
                progress.set_phase("matching")
            return _run_inspection_match_job_body(
                session,
                inspection_id=inspection_id,
                drawing_id=drawing_id,
                page=page,
                run_id_hint=run_id_hint,
                project_id=project_id,
                job_id=job_id,
                evidence_id=evidence_id,
                master_drawing_id=master_drawing_id,
                match_only=True,
            )
        _finalize_inspection_run_after_index(
            session,
            inspection_run_id=run_id_hint,
            finish_progress=True,
        )
        return "no_match"

    log_inspection_match_started(
        evidence_id=evidence_id,
        master_drawing_id=master_drawing_id,
        page=page,
        inspection_run_id=run_id_hint,
        project_id=project_id,
        job_id=job_id,
    )

    agent = InspectionLocationAgent()
    result = agent.run(
        session,
        evidence_id=evidence_id,
        master_drawing_id=master_drawing_id,
        page=page,
        inspection_run_id=run_id_hint,
        force_investigate=force_investigate and not match_only,
        investigate=not match_only,
    )
    status = result.status

    evidence = session.get(EvidenceRecord, evidence_id)
    investigation_meta: dict[str, Any] | None = None
    if evidence is not None:
        meta_raw = cast(dict[str, Any] | None, evidence.meta)
        if isinstance(meta_raw, dict):
            investigation_meta = meta_raw
    log_inspection_investigation_complete(
        evidence_id=evidence_id,
        master_drawing_id=master_drawing_id,
        investigation_meta=investigation_meta,
        inspection_run_id=run_id_hint,
    )

    log_inspection_match_result(
        evidence_id=evidence_id,
        master_drawing_id=master_drawing_id,
        result=_agent_result_for_logging(result),
        match_status=status,
        inspection_run_id=run_id_hint,
    )

    overlay_id = _latest_overlay_id(
        session,
        inspection_id=inspection_id,
        inspection_run_id=run_id_hint,
    )
    log_bbox = _bbox_from_agent_result(result)
    log_inspection_match_persisted(
        evidence_id=evidence_id,
        master_drawing_id=master_drawing_id,
        match_status=status,
        overlay_id=overlay_id,
        bbox=log_bbox if status in ("matched", "needs_review") else None,
        page=result.page,
        inspection_run_id=run_id_hint,
        region_id=result.region_id,
    )
    _finalize_inspection_run_after_match(
        session,
        inspection_run_id=run_id_hint,
        match_status=status,
    )
    return status


async def process_inspection_match_job(payload: dict[str, Any]) -> MatchStatus:
    """Run inspection match job in a worker thread (sync SQLAlchemy session)."""

    def _run() -> MatchStatus:
        from database import SessionLocal

        db = SessionLocal()
        try:
            return run_inspection_match_job(payload, db)
        finally:
            db.close()

    return await asyncio.to_thread(_run)
