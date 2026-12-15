"""
Storage service.

This project previously had table-backed demo endpoints (projects/submittals/rfis/etc).
Those ORM models and schemas have been removed. We keep this service as a placeholder
so routes can continue to import it while the new data model is designed.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone
from shutil import rmtree
from sqlalchemy import distinct, func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

# ---------------------------------------------------------------------------
# Rendered page image storage helpers (local storage, storage-key-based)
# ---------------------------------------------------------------------------

UPLOAD_ROOT = Path(__file__).parent.parent / "uploads"

# Projects created from the dashboard before any Procore sync.
LOCAL_COMPANY_PROCORE_ID = "local"
LOCAL_USER_EMAIL = "local@localhost"


def ensure_parent_dir(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def build_drawing_source_storage_key(project_id: int, drawing_id: int, filename: str) -> str:
    return f"drawings/source/project-{project_id}/drawing-{drawing_id}/{filename}"


def build_drawing_render_storage_key(project_id: int, drawing_id: int, page_number: int) -> str:
    return f"drawings/rendered/project-{project_id}/drawing-{drawing_id}/page-{page_number}.png"


def storage_key_to_abs_path(storage_key: str) -> Path:
    return UPLOAD_ROOT / storage_key


def write_bytes_to_storage_key(storage_key: str, data: bytes) -> Path:
    from services import object_storage

    abs_path = storage_key_to_abs_path(storage_key)
    ensure_parent_dir(abs_path)
    abs_path.write_bytes(data)
    object_storage.upload_bytes(storage_key, data)
    return abs_path


def get_storage_file_size(storage_key: str) -> int | None:
    from services import object_storage

    abs_path = storage_key_to_abs_path(storage_key)
    return object_storage.get_object_size(storage_key, abs_path)


def open_storage_path(storage_key: str) -> Path:
    from services import object_storage

    abs_path = storage_key_to_abs_path(storage_key)
    return object_storage.ensure_local_cached(storage_key, abs_path)


from typing import Any, Dict, List, Literal, Optional, Sequence, Set, cast

from models.models import (
    Company,
    User,
    UserCompany,
    Project,
    Finding,
    JobQueue,
    Drawing,
    DrawingRegion,
    DrawingInspectionReview,
    DrawingRendition,
    EvidenceRecord,
    EvidenceDrawingLink,
    UsageLog,
    InspectionRun,
    InspectionResult,
    DrawingOverlay,
    ProcoreWriteback,
)
from observability.workflow_logging import log_finding_created
from services.procore_connection_store import get_active_connection
from services.evidence_linking import replace_evidence_drawing_links
from services.dashboard import (
    get_current_drawing_for_project,
    get_project_inspection_coverage,
    get_unresolved_high_severity_diff_metric,
)

logger = logging.getLogger(__name__)


def _errors():
    """Import typed errors at call time so storage can load while errors.py is initializing."""
    import errors

    return errors


@dataclass(frozen=True)
class DrawingDeletionImpact:
    """Row counts for UI confirmation / audit before hard-deleting a drawing."""

    alignments_count: int
    diffs_count: int
    regions_count: int
    overlays_count: int
    findings_with_drawing_count: int
    evidence_links_count: int


class StorageService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Placeholder methods (return empty data until new models are defined)
    # ------------------------------------------------------------------

    def get_projects(
        self,
        company_id: Optional[int] = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[Project], int]:
        """List projects with pagination. Returns (items, total)."""
        q = self.db.query(Project)
        if company_id is not None:
            q = q.filter(Project.company_id == company_id)
        base = q.order_by(Project.name.asc())
        total = base.count()
        items = base.limit(limit).offset(offset).all()
        return items, total

    def get_project(self, project_id: int) -> Optional[Project]:
        return self.db.query(Project).filter(Project.id == project_id).first()

    def ensure_local_company(self) -> Company:
        """Company used for projects created in the app before a Procore import."""
        company = (
            self.db.query(Company)
            .filter(Company.procore_company_id == LOCAL_COMPANY_PROCORE_ID)
            .one_or_none()
        )
        if company is not None:
            return company
        company = Company(name="Local", procore_company_id=LOCAL_COMPANY_PROCORE_ID)
        self.db.add(company)
        self.db.flush()
        return company

    def ensure_local_user_for_company(self, company_id: int) -> User:
        """Member required by job queue rows (render, index, inspection match)."""
        user = (
            self.db.query(User)
            .filter(User.email == LOCAL_USER_EMAIL)
            .one_or_none()
        )
        if user is None:
            user = self.db.query(User).order_by(User.id.asc()).first()
        if user is None:
            user = User(email=LOCAL_USER_EMAIL)
            self.db.add(user)
            self.db.flush()
        link = (
            self.db.query(UserCompany)
            .filter(
                UserCompany.user_id == user.id,
                UserCompany.company_id == company_id,
            )
            .one_or_none()
        )
        if link is None:
            self.db.add(
                UserCompany(
                    user_id=cast(int, user.id),
                    company_id=company_id,
                    role="admin",
                )
            )
            self.db.flush()
        return user

    def job_user_id_for_project(self, project_id: int) -> int:
        """User id for a JobQueue row. Creates a local user when the database has none."""
        project = self.get_project(project_id)
        if project is None:
            raise _errors().ProjectNotFound(
                f"Project {project_id} not found",
                details={"project_id": project_id},
            )

        membership = (
            self.db.query(UserCompany)
            .filter(UserCompany.company_id == project.company_id)
            .first()
        )
        if membership is not None:
            return cast(int, membership.user_id)

        user = self.db.query(User).order_by(User.id.asc()).first()
        if user is None:
            user = self.ensure_local_user_for_company(cast(int, project.company_id))
        return cast(int, user.id)

    def create_local_project(self, name: str) -> Project:
        """Create a project with no drawings, evidence, or inspection runs."""
        cleaned = name.strip()
        if not cleaned:
            raise _errors().BadRequest("Project name is required")
        company = self.ensure_local_company()
        project = Project(
            company_id=cast(int, company.id),
            name=cleaned,
            procore_project_id=f"local-{uuid.uuid4().hex}",
            status="active",
        )
        self.db.add(project)
        self.db.flush()
        self.ensure_local_user_for_company(cast(int, company.id))
        self.db.commit()
        self.db.refresh(project)
        return project

    def get_project_master_drawing(self, project_id: int) -> Optional[Drawing]:
        """
        Resolve the single canonical master sheet for ``project_id``.

        **Primary:** ``projects.master_drawing_id`` when set, scoped with
        :meth:`get_drawing` so a stale FK returns ``None``.
        """
        project = self.get_project(project_id)
        if project is None:
            return None

        mid = getattr(project, "master_drawing_id", None)
        if mid is not None:
            return self.get_drawing(project_id, int(mid))

        return None

    def get_project_dashboard_summary(
        self,
        project_id: int,
        procore_user_id: Optional[str] = None,
        current_drawing_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        project = self.get_project(project_id)
        if project is None:
            return {}

        conn = None
        if procore_user_id:
            conn = get_active_connection(self.db, procore_user_id)

        connected = conn is not None
        active_company_id = conn.company_id if conn is not None else None
        project_company_id = cast(int, project.company_id)
        matches_active_company = bool(active_company_id == project_company_id) if active_company_id is not None else False

        current_drawing_row = get_current_drawing_for_project(
            self.db, project_id, current_drawing_id
        )
        canonical_master_id = getattr(project, "master_drawing_id", None)
        canonical_master_id_int = (
            cast(int, canonical_master_id) if canonical_master_id is not None else None
        )
        master_drawing_summary: Optional[Dict[str, Any]] = None
        if canonical_master_id_int is not None:
            md_row = self.get_drawing(project_id, canonical_master_id_int)
            if md_row is not None:
                master_drawing_summary = {
                    "id": cast(int, md_row.id),
                    "name": md_row.name,
                    "updated_at": md_row.updated_at,
                }

        # KPIs
        total_findings = self.db.query(Finding).filter(Finding.project_id == project_id).count()
        open_findings = self.db.query(Finding).filter(
            Finding.project_id == project_id,
            Finding.resolved.is_(False),
        ).count()
        drawings_count = self.db.query(Drawing).filter(Drawing.project_id == project_id).count()
        evidence_count = self.db.query(EvidenceRecord).filter(EvidenceRecord.project_id == project_id).count()
        inspections_count = self.db.query(InspectionRun).filter(InspectionRun.project_id == project_id).count()

        inspection_coverage = get_project_inspection_coverage(self.db, project_id)
        high_severity = get_unresolved_high_severity_diff_metric(self.db)

        # NOTE: Return datetimes as datetime objects. If the route uses a Pydantic response_model
        # (recommended), FastAPI will serialize these. If returning raw dict without a model,
        # you may want to .isoformat() them instead.
        return {
            "project": {
                "id": cast(int, project.id),
                "name": project.name,
                "company_id": project_company_id,
                "procore_project_id": getattr(project, "procore_project_id", None),
                "master_drawing_id": canonical_master_id_int,
            },
            "company_context": {
                "active_company_id": active_company_id,
                "project_company_id": project_company_id,
                "matches_active_company": matches_active_company,
            },
            "sync_health": {
                "connected": connected,
                "sync_status": getattr(project, "sync_status", None) or "idle",
                "project_last_sync_at": getattr(project, "last_sync_at", None),
                "token_expires_at": getattr(conn, "token_expires_at", None) if conn is not None else None,
                "error_message": None if connected else ("Not connected to Procore" if procore_user_id else None),
            },
            "current_drawing": (
                {
                    "id": cast(int, current_drawing_row.id),
                    "name": current_drawing_row.name,
                    "updated_at": current_drawing_row.updated_at,
                }
                if current_drawing_row
                else None
            ),
            "master_drawing": master_drawing_summary,
            "kpis": {
                "total_findings": total_findings,
                "open_findings": open_findings,
                "drawings_count": drawings_count,
                "evidence_count": evidence_count,
                "inspections_count": inspections_count,
                "inspection_coverage": inspection_coverage,
                "high_severity_diff_risk": high_severity,
            },
        }

    # ------------------------------------------------------------------
    # Inspection coverage counters (dashboard KPIs; backed by inspection_runs)
    # ------------------------------------------------------------------

    def count_project_master_drawings(self, project_id: int) -> int:
        """Count master drawings for inspection coverage (``projects.master_drawing_id``)."""
        project = self.get_project(project_id)
        if project is None:
            return 0
        return 1 if getattr(project, "master_drawing_id", None) is not None else 0

    def count_drawings_with_inspection_run(
        self,
        project_id: int,
        *,
        master_drawing_id: int | None = None,
    ) -> int:
        """
        Distinct master drawings in ``project_id`` with at least one complete row in
        ``inspection_runs`` (``status == 'complete'``).

        When ``master_drawing_id`` is set, returns ``0`` or ``1`` for that sheet only.
        """
        q = self.db.query(func.count(distinct(InspectionRun.master_drawing_id))).filter(
            InspectionRun.project_id == project_id,
            InspectionRun.status == "complete",
        )
        if master_drawing_id is not None:
            q = q.filter(InspectionRun.master_drawing_id == master_drawing_id)
        return int(q.scalar() or 0)

    def get_project_jobs(
        self,
        project_id: int,
        status: Optional[str] = None,
    ) -> List[JobQueue]:
        q = self.db.query(JobQueue).filter(JobQueue.project_id == project_id)

        if status == "active":
            # Include `pending` — workers claim pending jobs; without it, dashboards never see queued work.
            q = q.filter(JobQueue.status.in_(["pending", "queued", "running", "processing"]))
        elif status is not None:
            q = q.filter(JobQueue.status == status)

        q = q.order_by(JobQueue.updated_at.desc(), JobQueue.id.desc())
        return q.all()
    
        # ------------------------------------------------------------------
    # Drawings (Phase 1)
    # ------------------------------------------------------------------

    def set_project_master(self, project_id: int, drawing_id: int) -> None:
        """Declare the canonical master sheet for a project via ``projects.master_drawing_id``."""
        project = self.get_project(project_id)
        if project is None:
            raise _errors().ProjectNotFound(
                f"Project {project_id} not found",
                details={"project_id": project_id},
            )
        drawing = self.get_drawing_by_id(drawing_id)
        if drawing is None:
            raise _errors().DrawingNotFound(
                f"Drawing {drawing_id} not found",
                details={"drawing_id": drawing_id},
            )
        if cast(int, drawing.project_id) != project_id:
            raise _errors().Conflict(
                f"Drawing {drawing_id} belongs to project {drawing.project_id}, not {project_id}",
                details={"drawing_id": drawing_id, "project_id": project_id},
            )

        project.master_drawing_id = drawing_id  # type: ignore[assignment]

    def _project_has_no_canonical_master(self, project_id: int) -> bool:
        """True if the project exists and ``master_drawing_id`` is not set."""
        project = self.get_project(project_id)
        return project is not None and getattr(project, "master_drawing_id", None) is None

    def create_drawing(
        self,
        project_id: int,
        *,
        source: str,
        name: str,
        storage_key: str,
        content_type: str,
        page_count: Optional[int] = None,
    ) -> Drawing:
        """Persist a new drawing row and set it as the project canonical master."""
        drawing = Drawing(
            project_id=project_id,
            source=source,
            name=name,
            storage_key=storage_key,
            content_type=content_type,
            page_count=page_count,
        )
        self.db.add(drawing)
        try:
            self.db.flush()
            self.set_project_master(project_id, cast(int, drawing.id))
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(drawing)
        return drawing

    def create_auxiliary_drawing(
        self,
        project_id: int,
        *,
        source: str,
        name: str,
        storage_key: str,
        content_type: str,
        original_filename: str,
        page_count: Optional[int] = None,
    ) -> Drawing:
        """Persist a linked install-sheet drawing without changing the project master."""
        drawing = Drawing(
            project_id=project_id,
            source=source,
            name=name,
            storage_key=storage_key,
            content_type=content_type,
            page_count=page_count,
            original_filename=original_filename,
        )
        self.db.add(drawing)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(drawing)
        return drawing

    def list_drawings(self, project_id: int) -> List[Drawing]:
        return (
            self.db.query(Drawing)
            .filter(Drawing.project_id == project_id)
            .order_by(Drawing.created_at.desc(), Drawing.id.desc())
            .all()
        )

    def list_drawings_by_project(self, project_id: int) -> List[Drawing]:
        """List drawings for a project, newest-first. Stable ordering for selection UIs."""
        return (
            self.db.query(Drawing)
            .filter(Drawing.project_id == project_id)
            .order_by(Drawing.created_at.desc(), Drawing.id.desc())
            .all()
        )

    def get_drawing(self, project_id: int, drawing_id: int) -> Optional[Drawing]:
        return (
            self.db.query(Drawing)
            .filter(Drawing.project_id == project_id, Drawing.id == drawing_id)
            .first()
        )

    def drawing_exists_in_project(self, project_id: int, drawing_id: int) -> bool:
        """Whether a drawing exists in the project (single-column SELECT on ``drawings.id``).

        Prefer this for cheap existence checks when the DB may be behind the ORM (e.g. missing
        newer ``drawings.*`` columns); full row loads use ``get_drawing`` and require a migrated schema.
        """
        row = (
            self.db.query(Drawing.id)
            .filter(Drawing.project_id == project_id, Drawing.id == drawing_id)
            .first()
        )
        return row is not None

    def get_drawing_by_id(self, drawing_id: int) -> Optional[Drawing]:
        """Get a drawing by ID only (no project scope)."""
        return self.db.query(Drawing).filter(Drawing.id == drawing_id).first()

    def get_drawing_deletion_impact(
        self, project_id: int, drawing_id: int
    ) -> DrawingDeletionImpact:
        """Read-only counts for delete confirmation UIs. Raises if the drawing is not in the project."""
        if self.get_drawing(project_id, drawing_id) is None:
            raise _errors().DrawingNotFound(
                "Drawing not found",
                details={"drawing_id": drawing_id, "project_id": project_id},
            )
        return self._drawing_deletion_impact_counts(project_id, drawing_id)

    def _drawing_deletion_impact_counts(
        self, project_id: int, drawing_id: int
    ) -> DrawingDeletionImpact:
        regions_count = (
            self.db.query(DrawingRegion)
            .filter(DrawingRegion.master_drawing_id == drawing_id)
            .count()
        )
        overlays_count = (
            self.db.query(DrawingOverlay)
            .filter(DrawingOverlay.master_drawing_id == drawing_id)
            .count()
        )
        findings_with_drawing_count = (
            self.db.query(Finding)
            .filter(
                Finding.project_id == project_id,
                Finding.drawing_id == drawing_id,
            )
            .count()
        )
        evidence_links_count = (
            self.db.query(EvidenceDrawingLink)
            .filter(
                EvidenceDrawingLink.project_id == project_id,
                EvidenceDrawingLink.drawing_id == drawing_id,
            )
            .count()
        )
        return DrawingDeletionImpact(
            alignments_count=0,
            diffs_count=0,
            regions_count=regions_count,
            overlays_count=overlays_count,
            findings_with_drawing_count=findings_with_drawing_count,
            evidence_links_count=evidence_links_count,
        )

    def _paths_under_upload_root_for_keys(self, *storage_keys: Optional[str]) -> List[Path]:
        """Resolve storage keys to absolute paths only when they stay under UPLOAD_ROOT."""
        root = UPLOAD_ROOT.resolve()
        out: List[Path] = []
        for key in storage_keys:
            if not key:
                continue
            try:
                p = storage_key_to_abs_path(key).resolve()
            except OSError:
                continue
            try:
                p.relative_to(root)
            except ValueError:
                continue
            out.append(p)
        return out

    def delete_drawing_hard(self, project_id: int, drawing_id: int) -> None:
        """Hard-delete a drawing row, related ORM rows, evidence links, and local upload files.

        Findings' ``drawing_id`` is cleared via FK (SET NULL). ``projects.master_drawing_id``
        clears via FK when this drawing was the canonical master.

        Raises:
            DrawingNotFound: If the drawing does not exist in the project.
        """
        drawing = self.get_drawing(project_id, drawing_id)
        if drawing is None:
            raise _errors().DrawingNotFound(
                "Drawing not found",
                details={"drawing_id": drawing_id, "project_id": project_id},
            )

        # Read-only impact (for future logging / parity with GET delete-summary).
        _impact = self._drawing_deletion_impact_counts(project_id, drawing_id)
        logger.debug(
            "delete_drawing_hard impact drawing_id=%s project_id=%s %s",
            drawing_id,
            project_id,
            _impact,
        )

        paths: List[Path] = []
        remote_keys: List[str] = []
        sk = cast(Optional[str], drawing.storage_key)
        if sk:
            remote_keys.append(sk)
        paths.extend(self._paths_under_upload_root_for_keys(sk))

        for rn in self.list_drawing_renditions(drawing_id):
            ik = cast(Optional[str], getattr(rn, "image_storage_key", None))
            if ik:
                remote_keys.append(ik)
            paths.extend(self._paths_under_upload_root_for_keys(ik))

        deduped: List[Path] = []
        seen: Set[str] = set()
        for p in paths:
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                deduped.append(p)

        self.db.query(EvidenceDrawingLink).filter(
            EvidenceDrawingLink.project_id == project_id,
            EvidenceDrawingLink.drawing_id == drawing_id,
        ).delete(synchronize_session=False)

        # Clear any queued/active/failed jobs targeting this drawing so deleted uploads don't stay stuck.
        for job in (
            self.db.query(JobQueue)
            .filter(JobQueue.project_id == project_id)
            .all()
        ):
            payload = getattr(job, "payload", None)
            if isinstance(payload, dict) and (
                payload.get("drawing_id") == drawing_id
                or payload.get("master_drawing_id") == drawing_id
            ):
                self.db.delete(job)

        try:
            self.db.delete(drawing)
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise

        for path in deduped:
            try:
                if path.is_file():
                    path.unlink(missing_ok=True)
                elif path.is_dir():
                    rmtree(path, ignore_errors=True)
            except OSError:
                from observability.side_effects import log_side_effect_failed

                log_side_effect_failed(logger, "DRAWING_FILE_CLEANUP_FAILED", storage_path=str(path))

        from services import object_storage

        for key in dict.fromkeys(remote_keys):
            object_storage.delete_object(key)

    def set_drawing_processing_status(
        self,
        drawing_id: int,
        status: str,
        error: Optional[str] = None,
        page_count: Optional[int] = None,
    ) -> Drawing:
        drawing = self.get_drawing_by_id(drawing_id)
        if not drawing:
            raise _errors().DrawingNotFound(
                f"Drawing {drawing_id} not found",
                details={"drawing_id": drawing_id},
            )

        setattr(drawing, "processing_status", status)
        setattr(drawing, "processing_error", error)
        if page_count is not None:
            setattr(drawing, "page_count", page_count)

        self.db.add(drawing)
        self.db.commit()
        self.db.refresh(drawing)
        return drawing

    def upsert_drawing_rendition(
        self,
        drawing_id: int,
        page_number: int,
        image_storage_key: str,
        mime_type: str,
        width_px: Optional[int],
        height_px: Optional[int],
        file_size: Optional[int],
        render_status: str = "ready",
        error_message: Optional[str] = None,
    ) -> DrawingRendition:
        rendition = (
            self.db.query(DrawingRendition)
            .filter(
                DrawingRendition.drawing_id == drawing_id,
                DrawingRendition.page_number == page_number,
            )
            .first()
        )

        if rendition is None:
            rendition = DrawingRendition(
                drawing_id=drawing_id,
                page_number=page_number,
            )

        setattr(rendition, "image_storage_key", image_storage_key)
        setattr(rendition, "mime_type", mime_type)
        setattr(rendition, "width_px", width_px)
        setattr(rendition, "height_px", height_px)
        setattr(rendition, "file_size", file_size)
        setattr(rendition, "render_status", render_status)
        setattr(rendition, "error_message", error_message)

        self.db.add(rendition)
        self.db.commit()
        self.db.refresh(rendition)
        return rendition

    def get_drawing_rendition(
        self, drawing_id: int, page_number: int
    ) -> Optional[DrawingRendition]:
        return (
            self.db.query(DrawingRendition)
            .filter(
                DrawingRendition.drawing_id == drawing_id,
                DrawingRendition.page_number == page_number,
                DrawingRendition.render_status == "ready",
            )
            .first()
        )

    def list_drawing_renditions(self, drawing_id: int) -> List[DrawingRendition]:
        return (
            self.db.query(DrawingRendition)
            .filter(DrawingRendition.drawing_id == drawing_id)
            .order_by(DrawingRendition.page_number.asc())
            .all()
        )

    # ------------------------------------------------------------------
    # Drawing Regions (Phase 2)
    # ------------------------------------------------------------------

    def create_drawing_region(
        self,
        master_drawing_id: int,
        *,
        label: str,
        page: int = 1,
        geometry: Dict[str, Any],
        polygon_points: Optional[List[Any]] = None,
        inspection_type_tags: Optional[List[str]] = None,
        location_tags: Optional[List[str]] = None,
    ) -> DrawingRegion:
        from services.region_storage import create_drawing_region as _create

        try:
            return _create(
                self.db,
                master_drawing_id,
                label=label,
                page=page,
                geometry=geometry,
                polygon_points=polygon_points,
                inspection_type_tags=inspection_type_tags,
                location_tags=location_tags,
            )
        except ValueError as exc:
            raise _errors().BadRequest(str(exc)) from exc
        except SQLAlchemyError:
            self.db.rollback()
            raise

    def list_drawing_regions(self, master_drawing_id: int) -> List[DrawingRegion]:
        from services.region_storage import list_drawing_regions as _list

        return _list(self.db, master_drawing_id)

    def get_drawing_region(
        self,
        master_drawing_id: int,
        region_id: int,
    ) -> Optional[DrawingRegion]:
        from services.region_storage import get_drawing_region as _get

        return _get(self.db, master_drawing_id, region_id)

    def update_drawing_region(
        self,
        master_drawing_id: int,
        region_id: int,
        *,
        label: Optional[str] = None,
        page: Optional[int] = None,
        geometry: Optional[Dict[str, Any]] = None,
        polygon_points: Optional[List[Any]] | object = ...,
        inspection_type_tags: Optional[List[str]] = None,
        location_tags: Optional[List[str]] = None,
    ) -> Optional[DrawingRegion]:
        from services.region_storage import update_drawing_region as _update

        try:
            return _update(
                self.db,
                master_drawing_id,
                region_id,
                label=label,
                page=page,
                geometry=geometry,
                polygon_points=polygon_points,
                inspection_type_tags=inspection_type_tags,
                location_tags=location_tags,
            )
        except ValueError as exc:
            raise _errors().BadRequest(str(exc)) from exc
        except SQLAlchemyError:
            self.db.rollback()
            raise

    def delete_drawing_region(
        self,
        master_drawing_id: int,
        region_id: int,
    ) -> bool:
        from services.region_storage import delete_drawing_region as _delete

        try:
            return _delete(self.db, master_drawing_id, region_id)
        except SQLAlchemyError:
            self.db.rollback()
            raise

    # ------------------------------------------------------------------
    # Drawing inspection reviews (human pass / fail)
    # ------------------------------------------------------------------

    def create_drawing_inspection_review(
        self,
        *,
        project_id: int,
        outcome: Literal["passed", "failed"],
        inspection_run_id: int,
        region_id: Optional[int] = None,
        overlay_id: Optional[int] = None,
        notes: Optional[str] = None,
        reviewer_user_id: Optional[int] = None,
    ) -> DrawingInspectionReview:
        run = self.get_inspection_run(project_id, inspection_run_id)
        if run is None:
            raise _errors().InspectionRunNotFound(
                "Inspection run not found for this project",
                details={"inspection_run_id": inspection_run_id, "project_id": project_id},
            )
        master_drawing_id = cast(int, run.master_drawing_id)

        if region_id is not None:
            region = (
                self.db.query(DrawingRegion)
                .filter(DrawingRegion.id == region_id)
                .first()
            )
            if region is None:
                raise _errors().NotFound("Drawing region not found", details={"region_id": region_id})
            if cast(int, region.master_drawing_id) != master_drawing_id:
                raise _errors().BadRequest("Region does not belong to this review's master drawing")

        if overlay_id is not None:
            overlay = (
                self.db.query(DrawingOverlay)
                .filter(DrawingOverlay.id == overlay_id)
                .first()
            )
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
        self.db.add(row)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(row)
        return row

    def list_drawing_inspection_reviews(
        self,
        *,
        project_id: int,
        inspection_run_id: int,
    ) -> List[DrawingInspectionReview]:
        return (
            self.db.query(DrawingInspectionReview)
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

    def create_finding(
        self,
        project_id: int,
        *,
        type: str = "deviation",
        severity: str = "high",
        title: str,
        description: str,
        affected_items: Optional[List[str]] = None,
        drawing_id: Optional[int] = None,
        idempotency_key: Optional[str] = None,
    ) -> Finding:
        """Create a Finding (used by inspection pipeline, etc.)."""
        finding = Finding(
            project_id=project_id,
            type=type,
            severity=severity,
            title=title,
            description=description,
            affected_items=affected_items or [],
            drawing_id=drawing_id,
        )
        self.db.add(finding)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(finding)
        log_finding_created(
            project_id=cast(int, finding.project_id),
            finding_id=cast(int, finding.id),
            evidence_ids=None,
            finding_type=cast(str, finding.type),
            severity=cast(str, finding.severity),
        )
        return finding

    # ------------------------------------------------------------------
    # Evidence Records
    # ------------------------------------------------------------------

    def create_evidence_record(
        self,
        project_id: int,
        *,
        type: str,  # "spec" | "inspection_doc"
        title: str,
        storage_key: str,
        content_type: str,
        trade: Optional[str] = None,
        spec_section: Optional[str] = None,
        text_content: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
    ) -> EvidenceRecord:
        record = EvidenceRecord(
            project_id=project_id,
            type=type,
            trade=trade,
            spec_section=spec_section,
            title=title,
            storage_key=storage_key,
            content_type=content_type,
            text_content=text_content,
            meta=meta or {},
        )
        self.db.add(record)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(record)
        return record

    def list_evidence_records(
        self,
        project_id: int,
        *,
        type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[EvidenceRecord], int]:
        """List evidence records with pagination. Returns (items, total)."""
        q = self.db.query(EvidenceRecord).filter(EvidenceRecord.project_id == project_id)
        if type is not None:
            q = q.filter(EvidenceRecord.type == type)
        base = q.order_by(EvidenceRecord.created_at.desc(), EvidenceRecord.id.desc())
        total = base.count()
        items = base.limit(limit).offset(offset).all()
        return items, total

    def get_evidence_record(self, project_id: int, evidence_id: int) -> Optional[EvidenceRecord]:
        return (
            self.db.query(EvidenceRecord)
            .filter(EvidenceRecord.project_id == project_id, EvidenceRecord.id == evidence_id)
            .first()
        )

    def create_evidence_record_from_data(
        self,
        project_id: int,
        data: dict,
    ) -> EvidenceRecord:
        """Create evidence record from a dict (type, title, status, etc.)."""
        record = EvidenceRecord(
            project_id=project_id,
            type=data["type"],
            title=data["title"],
            status=data.get("status", "new"),
            source_id=data.get("source_id"),
            text_content=data.get("text_content"),
            dates=data.get("dates"),
            attachments_json=data.get("attachments_json"),
            cross_refs_json=data.get("cross_refs_json"),
        )
        self.db.add(record)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(record)
        return record

    def update_evidence_record(
        self,
        project_id: int,
        evidence_id: int,
        updates: dict,
    ) -> Optional[EvidenceRecord]:
        record = self.get_evidence_record(project_id, evidence_id)
        if record is None:
            return None

        for key, value in updates.items():
            if hasattr(record, key):
                setattr(record, key, value)

        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise

        self.db.refresh(record)
        return record

    def relink_evidence_to_drawings(
        self,
        project_id: int,
        evidence_id: int,
    ) -> List[EvidenceDrawingLink]:
        record = self.get_evidence_record(project_id=project_id, evidence_id=evidence_id)
        if record is None:
            return []
        return replace_evidence_drawing_links(self.db, record)

    def list_evidence_drawing_links(
        self,
        project_id: int,
        evidence_id: int,
    ) -> List[EvidenceDrawingLink]:
        return (
            self.db.query(EvidenceDrawingLink)
            .filter(
                EvidenceDrawingLink.project_id == project_id,
                EvidenceDrawingLink.evidence_id == evidence_id,
            )
            .order_by(EvidenceDrawingLink.id.asc())
            .all()
        )

    def create_manual_evidence_drawing_link(
        self,
        project_id: int,
        evidence_id: int,
        *,
        drawing_id: int,
        link_type: str = "manual",
        matched_text: Optional[str] = None,
        confidence: Optional[float] = None,
        source: str = "manual",
        is_primary: bool = False,
    ) -> EvidenceDrawingLink:
        link = EvidenceDrawingLink(
            project_id=project_id,
            evidence_id=evidence_id,
            drawing_id=drawing_id,
            link_type=link_type,
            matched_text=matched_text,
            confidence=confidence,
            source=source,
            is_primary=is_primary,
        )
        self.db.add(link)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(link)
        return link

    def delete_evidence_record(
        self,
        project_id: int,
        evidence_id: int,
    ) -> bool:
        record = self.get_evidence_record(project_id, evidence_id)
        if record is None:
            return False

        try:
            self.db.delete(record)
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise

        return True

    def upsert_rfi_evidence_record(
        self,
        project_id: int,
        *,
        source_id: str,
        title: str,
        status: str,
        text_content: Optional[str] = None,
        dates: Optional[Dict[str, Any]] = None,
        attachments_json: Optional[List[Any]] = None,
        cross_refs_json: Optional[List[Any]] = None,
    ) -> EvidenceRecord:
        record = (
            self.db.query(EvidenceRecord)
            .filter(
                EvidenceRecord.project_id == project_id,
                EvidenceRecord.type == "rfi",
                EvidenceRecord.source_id == source_id,
            )
            .first()
        )

        if record is None:
            record = EvidenceRecord(
                project_id=project_id,
                type="rfi",
                source_id=source_id,
            )
            self.db.add(record)

        setattr(record, "title", title)
        setattr(record, "status", status)
        setattr(record, "text_content", text_content)
        setattr(record, "dates", dates or {})
        setattr(record, "attachments_json", attachments_json or [])
        setattr(record, "cross_refs_json", cross_refs_json or [])

        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise

        self.db.refresh(record)
        return record

    # ------------------------------------------------------------------
    # Inspection Runs
    # ------------------------------------------------------------------

    def create_inspection_run(
        self,
        project_id: int,
        master_drawing_id: int,
        evidence_id: Optional[int] = None,
        inspection_type: Optional[str] = None,
        *,
        idempotency_key: Optional[str] = None,
    ) -> InspectionRun:
        run = InspectionRun(
            project_id=project_id,
            master_drawing_id=master_drawing_id,
            evidence_id=evidence_id,
            inspection_type=inspection_type,
            status="queued",
        )
        self.db.add(run)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(run)
        return run

    def get_inspection_run(self, project_id: int, run_id: int) -> Optional[InspectionRun]:
        return (
            self.db.query(InspectionRun)
            .filter(InspectionRun.project_id == project_id, InspectionRun.id == run_id)
            .first()
        )

    def list_inspection_runs(
        self,
        project_id: int,
        *,
        master_drawing_id: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[InspectionRun], int]:
        """List inspection runs with pagination. Returns (items, total)."""
        q = self.db.query(InspectionRun).filter(InspectionRun.project_id == project_id)
        if master_drawing_id is not None:
            q = q.filter(InspectionRun.master_drawing_id == master_drawing_id)
        if status is not None:
            q = q.filter(InspectionRun.status == status)
        base = q.order_by(InspectionRun.created_at.desc(), InspectionRun.id.desc())
        total = base.count()
        items = base.limit(limit).offset(offset).all()
        return items, total

    def update_inspection_run_status(
        self,
        run_id: int,
        status: str,
        *,
        started_at: Optional[datetime] = None,
        completed_at: Optional[datetime] = None,
        error_message: Optional[str] = None,
        clear_error_message: bool = False,
        inspection_type: Optional[str] = None,
    ) -> Optional[InspectionRun]:
        run = self.db.query(InspectionRun).filter(InspectionRun.id == run_id).first()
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
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(run)
        return run

    def get_inspection_run_with_details(
        self,
        project_id: int,
        inspection_run_id: int,
    ) -> Optional[Dict[str, Any]]:
        """
        Convenience helper for builder/writeback flows.

        Returns dict with:
          - run: InspectionRun
          - project: Project (validated)
          - master_drawing: Drawing
          - evidence: EvidenceRecord | None
          - inspection_result: latest InspectionResult | None
          - overlays: List[DrawingOverlay] filtered to this run
          - findings: List[Finding] linked via overlays/diffs
        """
        run = self.get_inspection_run(project_id, inspection_run_id)
        if run is None:
            return None

        project = self.get_project(project_id)
        if project is None:
            return None

        master_drawing = (
            self.db.query(Drawing)
            .filter(Drawing.id == cast(int, run.master_drawing_id))
            .first()
        )
        if master_drawing is None:
            return None

        evidence: Optional[EvidenceRecord] = None
        if getattr(run, "evidence_id", None) is not None:
            evidence = self.get_evidence_record(project_id, cast(int, run.evidence_id))

        inspection_result = (
            self.db.query(InspectionResult)
            .filter(InspectionResult.inspection_run_id == cast(int, run.id))
            .order_by(InspectionResult.created_at.desc())
            .first()
        )

        overlays = self.list_overlays_for_inspection_run(cast(int, run.id))
        findings = self.list_findings_for_inspection_run(
            cast(int, run.id),
            overlays=overlays,
        )

        return {
            "run": run,
            "project": project,
            "master_drawing": master_drawing,
            "evidence": evidence,
            "inspection_result": inspection_result,
            "overlays": overlays,
            "findings": findings,
        }

    # ------------------------------------------------------------------
    # Inspection Results + Overlays
    # ------------------------------------------------------------------

    def create_inspection_result(
        self,
        run_id: int,
        outcome: str,
        notes: Optional[str] = None,
        *,
        idempotency_key: Optional[str] = None,
    ) -> InspectionResult:
        result = InspectionResult(
            inspection_run_id=run_id,
            outcome=outcome,
            notes=notes,
        )
        self.db.add(result)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(result)
        return result

    def create_drawing_overlay(
        self,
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
        """Create overlay scoped to an inspection run."""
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
        self.db.add(overlay)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(overlay)
        return overlay

    def list_drawing_overlays(
        self,
        master_drawing_id: int,
        *,
        inspection_run_id: Optional[int] = None,
    ) -> List[DrawingOverlay]:
        q = (
            self.db.query(DrawingOverlay)
            .filter(DrawingOverlay.master_drawing_id == master_drawing_id)
        )
        if inspection_run_id is not None:
            q = q.filter(DrawingOverlay.inspection_run_id == inspection_run_id)
        return (
            q.order_by(DrawingOverlay.created_at.desc(), DrawingOverlay.id.desc())
            .all()
        )

    def list_overlays_for_inspection_run(
        self,
        inspection_run_id: int,
    ) -> List[DrawingOverlay]:
        """List overlays originating from a specific inspection run."""
        return (
            self.db.query(DrawingOverlay)
            .filter(DrawingOverlay.inspection_run_id == inspection_run_id)
            .order_by(DrawingOverlay.created_at.desc(), DrawingOverlay.id.desc())
            .all()
        )

    def list_findings_for_inspection_run(
        self,
        inspection_run_id: int,
        *,
        overlays: Optional[Sequence[DrawingOverlay]] = None,
    ) -> List[Finding]:
        """
        Return Findings associated with an inspection run.

        Looks for ``finding_id`` stored in overlay ``meta``.
        Optionally accept pre-fetched overlays to avoid duplicate queries.
        """
        overlay_records = list(overlays) if overlays is not None else self.list_overlays_for_inspection_run(inspection_run_id)
        finding_ids: Set[int] = set()

        for overlay in overlay_records:
            meta = getattr(overlay, "meta", None)
            if isinstance(meta, dict):
                candidate = meta.get("finding_id")
                if isinstance(candidate, int):
                    finding_ids.add(candidate)
                elif candidate is not None:
                    try:
                        candidate_int = int(candidate)
                    except (TypeError, ValueError):
                        candidate_int = None
                    if candidate_int is not None:
                        finding_ids.add(candidate_int)

        if not finding_ids:
            return []

        return (
            self.db.query(Finding)
            .filter(Finding.id.in_(finding_ids))
            .order_by(Finding.created_at.desc(), Finding.id.desc())
            .all()
        )

    def get_submittals(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    def get_submittal(self, submittal_id: str) -> Optional[Dict[str, Any]]:
        return None

    def create_submittal(self, submittal_data: dict) -> Dict[str, Any]:
        return dict(submittal_data)

    def update_submittal(self, submittal_id: str, updates: dict) -> Optional[Dict[str, Any]]:
        return None

    def get_rfis(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    def get_rfi(self, rfi_id: str) -> Optional[Dict[str, Any]]:
        return None

    def create_rfi(self, rfi_data: dict) -> Dict[str, Any]:
        return dict(rfi_data)

    def update_rfi(self, rfi_id: str, updates: dict) -> Optional[Dict[str, Any]]:
        return None

    def get_inspections(
        self,
        project_id: Optional[str] = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[Dict[str, Any]], int]:
        """List inspections with pagination. Returns (items, total). Placeholder: always empty."""
        return [], 0

    def get_inspection(self, inspection_id: str) -> Optional[Dict[str, Any]]:
        return None

    def create_inspection(self, inspection_data: dict) -> Dict[str, Any]:
        return dict(inspection_data)

    def update_inspection(self, inspection_id: str, updates: dict) -> Optional[Dict[str, Any]]:
        return None

    def get_objects(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    def get_object(self, object_id: str) -> Optional[Dict[str, Any]]:
        return None

    def get_insights(
        self,
        project_id: Optional[int] = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[Finding], int]:
        """List AI findings/insights with pagination. Returns (items, total)."""
        q = self.db.query(Finding)
        if project_id is not None:
            q = q.filter(Finding.project_id == project_id)
        base = q.order_by(Finding.created_at.desc(), Finding.id.desc())
        total = base.count()
        items = (
            base.limit(limit)
            .offset(offset)
            .all()
        )
        return items, total

    def get_project_findings(
        self,
        project_id: int,
        limit: Optional[int] = None,
    ) -> List[Finding]:
        """List findings for a project (dashboard). Use get_insights for paginated insights page."""
        q = (
            self.db.query(Finding)
            .filter(Finding.project_id == project_id)
        )
        q = q.order_by(Finding.created_at.desc(), Finding.id.desc())
        if limit is not None:
            q = q.limit(limit)
        return q.all()

    def list_findings_by_project(
        self,
        project_id: int,
        limit: Optional[int] = None,
    ) -> List[Finding]:
        """List findings for a project (same as get_project_findings; alias for callers expecting this name)."""
        return self.get_project_findings(project_id, limit=limit)

    def count_project_findings(self, project_id: int) -> int:
        """Count findings for a project (for pagination metadata)."""
        return self.db.query(Finding).filter(Finding.project_id == project_id).count()

    def get_finding(
        self,
        finding_id: int,
        project_id: Optional[int] = None,
    ) -> Optional[Finding]:
        q = self.db.query(Finding).filter(Finding.id == finding_id)
        if project_id is not None:
            q = q.filter(Finding.project_id == project_id)
        return q.first()

    def resolve_insight(self, insight_id: int) -> Optional[Finding]:
        finding = self.db.query(Finding).filter(Finding.id == insight_id).first()
        if finding is None:
            return None

        setattr(finding, "resolved", True)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(finding)
        return finding

    def create_usage_log(
        self,
        user_id: int,
        action: str,
        *,
        company_id: Optional[int] = None,
        resource_type: Optional[str] = None,
        processing_time: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> UsageLog:
        """Create a UsageLog entry for telemetry/monitoring. Optionally called after diff runs."""
        log = UsageLog(
            user_id=user_id,
            company_id=company_id,
            action=action,
            resource_type=resource_type,
            processing_time=processing_time,
            log_metadata=metadata,
        )
        self.db.add(log)
        try:
            self.db.commit()
        except SQLAlchemyError:
            self.db.rollback()
            raise
        self.db.refresh(log)
        return log

    def create_procore_writeback(
        self,
        *,
        project_id: int,
        writeback_type: str,
        mode: str,
        idempotency_key: str,
        inspection_run_id: Optional[int] = None,
        finding_id: Optional[int] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> ProcoreWriteback:
        row = ProcoreWriteback(
            project_id=project_id,
            inspection_run_id=inspection_run_id,
            finding_id=finding_id,
            writeback_type=writeback_type,
            mode=mode,
            status="in_progress",
            payload=payload,
            idempotency_key=idempotency_key,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def update_procore_writeback(
        self,
        writeback_id: int,
        *,
        status: str,
        procore_response: Optional[Dict[str, Any]] = None,
        resource_reference: Optional[Dict[str, Any]] = None,
    ) -> Optional[ProcoreWriteback]:
        row = self.db.query(ProcoreWriteback).filter(ProcoreWriteback.id == writeback_id).first()
        if row is None:
            return None
        row.status = status  # type: ignore[assignment]
        if procore_response is not None:
            row.procore_response = procore_response  # type: ignore[assignment]
        if resource_reference is not None:
            row.resource_reference = resource_reference  # type: ignore[assignment]
        self.db.commit()
        self.db.refresh(row)
        return row

    def get_dashboard_stats(self) -> Dict[str, Any]:
        return {
            "total_projects": 0,
            "active_projects": 0,
            "total_submittals": 0,
            "pending_review": 0,
            "approved_today": 0,
            "open_rfis": 0,
            "overdue_rfis": 0,
            "scheduled_inspections": 0,
            "pass_rate": 100,
            "ai_insights_count": 0,
            "critical_alerts": 0,
        }


def get_project_master_drawing(db: Session, project_id: int) -> Optional[Drawing]:
    """Resolve the project master; see :meth:`StorageService.get_project_master_drawing`."""
    return StorageService(db).get_project_master_drawing(project_id)
