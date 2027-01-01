"""
Storage service.

This project previously had table-backed demo endpoints (projects/submittals/rfis/etc).
Those ORM models and schemas have been removed. We keep this service as a placeholder
so routes can continue to import it while the new data model is designed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime
from sqlalchemy import distinct, func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

# ---------------------------------------------------------------------------
# Rendered page image storage helpers (local storage, storage-key-based)
# ---------------------------------------------------------------------------

UPLOAD_ROOT = Path(__file__).parent.parent / "uploads"

# Projects created from the dashboard before any Procore sync.
from services.project_store import LOCAL_COMPANY_PROCORE_ID, LOCAL_USER_EMAIL  # noqa: E402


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
from services.dashboard import get_project_dashboard_summary
from services import (
    catalog_placeholders,
    drawing_deletion,
    drawing_store,
    evidence_store,
    finding_store,
    inspection_review_store,
    inspection_run_store,
    project_store,
    procore_writeback_store,
    usage_store,
)
from services.drawing_deletion import DrawingDeletionImpact

logger = logging.getLogger(__name__)


def _errors():
    """Import typed errors at call time so storage can load while errors.py is initializing."""
    import errors

    return errors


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
        company_ids: Optional[List[int]] = None,
    ) -> tuple[List[Project], int]:
        """List projects with pagination. Returns (items, total)."""
        return project_store.get_projects(
            self.db, company_id, limit=limit, offset=offset, company_ids=company_ids
        )

    def get_project(self, project_id: int) -> Optional[Project]:
        return project_store.get_project(self.db, project_id)

    def ensure_local_company(self) -> Company:
        """Company used for projects created in the app before a Procore import."""
        return project_store.ensure_local_company(self.db)

    def ensure_local_user_for_company(self, company_id: int) -> User:
        """Member required by job queue rows (render, index, inspection match)."""
        return project_store.ensure_local_user_for_company(self.db, company_id)

    def job_user_id_for_project(self, project_id: int) -> int:
        """User id for a JobQueue row. Creates a local user when the database has none."""
        return project_store.job_user_id_for_project(self.db, project_id)

    def create_local_project(self, name: str) -> Project:
        """Create a project with no drawings, evidence, or inspection runs."""
        return project_store.create_local_project(self.db, name)

    def create_project_for_company(self, name: str, company_id: int) -> Project:
        """Create a project under the signed-in user's company."""
        return project_store.create_project_for_company(self.db, name, company_id)

    def get_project_master_drawing(self, project_id: int) -> Optional[Drawing]:
        """
        Resolve the single canonical master sheet for ``project_id``.

        **Primary:** ``projects.master_drawing_id`` when set, scoped to the
        project so a stale foreign key returns ``None``.
        """
        return project_store.get_project_master_drawing(self.db, project_id)

    def get_project_dashboard_summary(
        self,
        project_id: int,
        procore_user_id: Optional[str] = None,
        current_drawing_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        return get_project_dashboard_summary(
            self.db,
            project_id,
            procore_user_id,
            current_drawing_id,
        )

    # ------------------------------------------------------------------
    # Inspection coverage counters (dashboard KPIs; backed by inspection_runs)
    # ------------------------------------------------------------------

    def count_project_master_drawings(self, project_id: int) -> int:
        """Count master drawings for inspection coverage (``projects.master_drawing_id``)."""
        return project_store.count_project_master_drawings(self.db, project_id)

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
        return project_store.count_drawings_with_inspection_run(
            self.db, project_id, master_drawing_id=master_drawing_id
        )

    def get_project_jobs(
        self,
        project_id: int,
        status: Optional[str] = None,
    ) -> List[JobQueue]:
        return project_store.get_project_jobs(self.db, project_id, status)
    
        # ------------------------------------------------------------------
    # Drawings (Phase 1)
    # ------------------------------------------------------------------

    def set_project_master(self, project_id: int, drawing_id: int) -> None:
        """Declare the canonical master sheet for a project via ``projects.master_drawing_id``."""
        drawing_store.set_project_master(self.db, project_id, drawing_id)

    def _project_has_no_canonical_master(self, project_id: int) -> bool:
        """True if the project exists and ``master_drawing_id`` is not set."""
        return drawing_store.project_has_no_canonical_master(self.db, project_id)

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
        return drawing_store.create_drawing(
            self.db,
            project_id,
            source=source,
            name=name,
            storage_key=storage_key,
            content_type=content_type,
            page_count=page_count,
        )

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
        return drawing_store.create_auxiliary_drawing(
            self.db,
            project_id,
            source=source,
            name=name,
            storage_key=storage_key,
            content_type=content_type,
            original_filename=original_filename,
            page_count=page_count,
        )

    def list_drawings(self, project_id: int) -> List[Drawing]:
        return drawing_store.list_drawings(self.db, project_id)

    def list_master_drawings(self, project_id: int) -> List[Drawing]:
        """Master sheets only. Inspection and linked evidence drawings stay off this list."""
        return drawing_store.list_master_drawings(self.db, project_id)

    def list_drawings_by_project(self, project_id: int) -> List[Drawing]:
        """List master sheets for a project, newest-first. Stable ordering for selection UIs."""
        return drawing_store.list_master_drawings(self.db, project_id)

    def get_drawing(self, project_id: int, drawing_id: int) -> Optional[Drawing]:
        return drawing_store.get_drawing(self.db, project_id, drawing_id)

    def drawing_exists_in_project(self, project_id: int, drawing_id: int) -> bool:
        """Whether a drawing exists in the project (single-column SELECT on ``drawings.id``)."""
        return drawing_store.drawing_exists_in_project(self.db, project_id, drawing_id)

    def get_drawing_by_id(self, drawing_id: int) -> Optional[Drawing]:
        """Get a drawing by ID only (no project scope)."""
        return drawing_store.get_drawing_by_id(self.db, drawing_id)

    def get_drawing_deletion_impact(
        self, project_id: int, drawing_id: int
    ) -> DrawingDeletionImpact:
        """Read-only counts for delete confirmation UIs. Raises if the drawing is not in the project."""
        return drawing_deletion.get_drawing_deletion_impact(self.db, project_id, drawing_id)

    def _drawing_deletion_impact_counts(
        self, project_id: int, drawing_id: int
    ) -> DrawingDeletionImpact:
        return drawing_deletion.drawing_deletion_impact_counts(self.db, project_id, drawing_id)

    def _paths_under_upload_root_for_keys(self, *storage_keys: Optional[str]) -> List[Path]:
        """Resolve storage keys to absolute paths only when they stay under UPLOAD_ROOT."""
        return drawing_deletion.paths_under_upload_root_for_keys(*storage_keys)

    def delete_drawing_hard(self, project_id: int, drawing_id: int) -> None:
        """Hard-delete a drawing row, related ORM rows, evidence links, and local upload files."""
        drawing_deletion.delete_drawing_hard(self.db, project_id, drawing_id)

    def set_drawing_processing_status(
        self,
        drawing_id: int,
        status: str,
        error: Optional[str] = None,
        page_count: Optional[int] = None,
    ) -> Drawing:
        return drawing_store.set_drawing_processing_status(
            self.db, drawing_id, status, error=error, page_count=page_count
        )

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
        return drawing_store.upsert_drawing_rendition(
            self.db,
            drawing_id,
            page_number,
            image_storage_key,
            mime_type,
            width_px,
            height_px,
            file_size,
            render_status=render_status,
            error_message=error_message,
        )

    def get_drawing_rendition(
        self, drawing_id: int, page_number: int
    ) -> Optional[DrawingRendition]:
        return drawing_store.get_drawing_rendition(self.db, drawing_id, page_number)

    def list_drawing_renditions(self, drawing_id: int) -> List[DrawingRendition]:
        return drawing_store.list_drawing_renditions(self.db, drawing_id)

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
        return inspection_review_store.create_drawing_inspection_review(
            self.db,
            project_id=project_id,
            outcome=outcome,
            inspection_run_id=inspection_run_id,
            region_id=region_id,
            overlay_id=overlay_id,
            notes=notes,
            reviewer_user_id=reviewer_user_id,
        )

    def list_drawing_inspection_reviews(
        self,
        *,
        project_id: int,
        inspection_run_id: int,
    ) -> List[DrawingInspectionReview]:
        return inspection_review_store.list_drawing_inspection_reviews(
            self.db,
            project_id=project_id,
            inspection_run_id=inspection_run_id,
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
        source: str = "human",
    ) -> Finding:
        """Create a Finding (used by inspection pipeline, etc.)."""
        return finding_store.create_finding(
            self.db,
            project_id,
            type=type,
            severity=severity,
            title=title,
            description=description,
            affected_items=affected_items,
            drawing_id=drawing_id,
            idempotency_key=idempotency_key,
            source=source,
        )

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
        return evidence_store.create_evidence_record(
            self.db,
            project_id,
            type=type,
            title=title,
            storage_key=storage_key,
            content_type=content_type,
            trade=trade,
            spec_section=spec_section,
            text_content=text_content,
            meta=meta,
        )

    def list_evidence_records(
        self,
        project_id: int,
        *,
        type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[EvidenceRecord], int]:
        """List evidence records with pagination. Returns (items, total)."""
        return evidence_store.list_evidence_records(
            self.db, project_id, type=type, limit=limit, offset=offset
        )

    def get_evidence_record(self, project_id: int, evidence_id: int) -> Optional[EvidenceRecord]:
        return evidence_store.get_evidence_record(self.db, project_id, evidence_id)

    def create_evidence_record_from_data(
        self,
        project_id: int,
        data: dict,
    ) -> EvidenceRecord:
        """Create evidence record from a dict (type, title, status, etc.)."""
        return evidence_store.create_evidence_record_from_data(self.db, project_id, data)

    def update_evidence_record(
        self,
        project_id: int,
        evidence_id: int,
        updates: dict,
    ) -> Optional[EvidenceRecord]:
        return evidence_store.update_evidence_record(self.db, project_id, evidence_id, updates)

    def relink_evidence_to_drawings(
        self,
        project_id: int,
        evidence_id: int,
    ) -> List[EvidenceDrawingLink]:
        return evidence_store.relink_evidence_to_drawings(self.db, project_id, evidence_id)

    def list_evidence_drawing_links(
        self,
        project_id: int,
        evidence_id: int,
    ) -> List[EvidenceDrawingLink]:
        return evidence_store.list_evidence_drawing_links(self.db, project_id, evidence_id)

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
        return evidence_store.create_manual_evidence_drawing_link(
            self.db,
            project_id,
            evidence_id,
            drawing_id=drawing_id,
            link_type=link_type,
            matched_text=matched_text,
            confidence=confidence,
            source=source,
            is_primary=is_primary,
        )

    def delete_evidence_record(
        self,
        project_id: int,
        evidence_id: int,
    ) -> bool:
        return evidence_store.delete_evidence_record(self.db, project_id, evidence_id)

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
        return evidence_store.upsert_rfi_evidence_record(
            self.db,
            project_id,
            source_id=source_id,
            title=title,
            status=status,
            text_content=text_content,
            dates=dates,
            attachments_json=attachments_json,
            cross_refs_json=cross_refs_json,
        )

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
        return inspection_run_store.create_inspection_run(
            self.db,
            project_id,
            master_drawing_id,
            evidence_id,
            inspection_type,
            idempotency_key=idempotency_key,
        )

    def get_inspection_run(self, project_id: int, run_id: int) -> Optional[InspectionRun]:
        return inspection_run_store.get_inspection_run(self.db, project_id, run_id)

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
        return inspection_run_store.list_inspection_runs(
            self.db,
            project_id,
            master_drawing_id=master_drawing_id,
            status=status,
            limit=limit,
            offset=offset,
        )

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
        return inspection_run_store.update_inspection_run_status(
            self.db,
            run_id,
            status,
            started_at=started_at,
            completed_at=completed_at,
            error_message=error_message,
            clear_error_message=clear_error_message,
            inspection_type=inspection_type,
        )

    def get_inspection_run_with_details(
        self,
        project_id: int,
        inspection_run_id: int,
    ) -> Optional[Dict[str, Any]]:
        """Run plus project, master drawing, evidence, latest result, overlays, and findings."""
        return inspection_run_store.get_inspection_run_with_details(
            self.db, project_id, inspection_run_id
        )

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
        source: str = "human",
    ) -> InspectionResult:
        return inspection_run_store.create_inspection_result(
            self.db,
            run_id,
            outcome,
            notes,
            idempotency_key=idempotency_key,
            source=source,
        )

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
        return inspection_run_store.create_drawing_overlay(
            self.db,
            master_drawing_id,
            geometry,
            status,
            meta,
            inspection_run_id=inspection_run_id,
            label=label,
            severity=severity,
            confidence_label=confidence_label,
            inspection_date=inspection_date,
            tags_json=tags_json,
            idempotency_key=idempotency_key,
        )

    def list_drawing_overlays(
        self,
        master_drawing_id: int,
        *,
        inspection_run_id: Optional[int] = None,
    ) -> List[DrawingOverlay]:
        return inspection_run_store.list_drawing_overlays(
            self.db, master_drawing_id, inspection_run_id=inspection_run_id
        )

    def list_overlays_for_inspection_run(
        self,
        inspection_run_id: int,
    ) -> List[DrawingOverlay]:
        """List overlays originating from a specific inspection run."""
        return inspection_run_store.list_overlays_for_inspection_run(self.db, inspection_run_id)

    def list_findings_for_inspection_run(
        self,
        inspection_run_id: int,
        *,
        overlays: Optional[Sequence[DrawingOverlay]] = None,
    ) -> List[Finding]:
        """Return findings whose ids are stored on the run's overlay meta."""
        return inspection_run_store.list_findings_for_inspection_run(
            self.db, inspection_run_id, overlays=overlays
        )

    def get_submittals(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return catalog_placeholders.get_submittals(project_id)

    def get_submittal(self, submittal_id: str) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.get_submittal(submittal_id)

    def create_submittal(self, submittal_data: dict) -> Dict[str, Any]:
        return catalog_placeholders.create_submittal(submittal_data)

    def update_submittal(self, submittal_id: str, updates: dict) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.update_submittal(submittal_id, updates)

    def get_rfis(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return catalog_placeholders.get_rfis(project_id)

    def get_rfi(self, rfi_id: str) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.get_rfi(rfi_id)

    def create_rfi(self, rfi_data: dict) -> Dict[str, Any]:
        return catalog_placeholders.create_rfi(rfi_data)

    def update_rfi(self, rfi_id: str, updates: dict) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.update_rfi(rfi_id, updates)

    def get_inspections(
        self,
        project_id: Optional[str] = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[List[Dict[str, Any]], int]:
        """List inspections with pagination. Returns (items, total). Placeholder: always empty."""
        return catalog_placeholders.get_inspections(project_id, limit=limit, offset=offset)

    def get_inspection(self, inspection_id: str) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.get_inspection(inspection_id)

    def create_inspection(self, inspection_data: dict) -> Dict[str, Any]:
        return catalog_placeholders.create_inspection(inspection_data)

    def update_inspection(self, inspection_id: str, updates: dict) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.update_inspection(inspection_id, updates)

    def get_objects(self, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return catalog_placeholders.get_objects(project_id)

    def get_object(self, object_id: str) -> Optional[Dict[str, Any]]:
        return catalog_placeholders.get_object(object_id)

    def get_insights(
        self,
        project_id: Optional[int] = None,
        *,
        limit: int = 50,
        offset: int = 0,
        company_ids: Optional[List[int]] = None,
    ) -> tuple[List[Finding], int]:
        """List AI findings/insights with pagination. Returns (items, total)."""
        return finding_store.get_insights(
            self.db, project_id, limit=limit, offset=offset, company_ids=company_ids
        )

    def get_project_findings(
        self,
        project_id: int,
        limit: Optional[int] = None,
    ) -> List[Finding]:
        """List findings for a project (dashboard). Use get_insights for paginated insights page."""
        return finding_store.get_project_findings(self.db, project_id, limit=limit)

    def list_findings_by_project(
        self,
        project_id: int,
        limit: Optional[int] = None,
    ) -> List[Finding]:
        """List findings for a project (same as get_project_findings; alias for callers expecting this name)."""
        return finding_store.list_findings_by_project(self.db, project_id, limit=limit)

    def count_project_findings(self, project_id: int) -> int:
        """Count findings for a project (for pagination metadata)."""
        return finding_store.count_project_findings(self.db, project_id)

    def get_finding(
        self,
        finding_id: int,
        project_id: Optional[int] = None,
    ) -> Optional[Finding]:
        return finding_store.get_finding(self.db, finding_id, project_id)

    def resolve_insight(self, insight_id: int) -> Optional[Finding]:
        return finding_store.resolve_insight(self.db, insight_id)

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
        return usage_store.create_usage_log(
            self.db,
            user_id,
            action,
            company_id=company_id,
            resource_type=resource_type,
            processing_time=processing_time,
            metadata=metadata,
        )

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
        return procore_writeback_store.create_procore_writeback(
            self.db,
            project_id=project_id,
            writeback_type=writeback_type,
            mode=mode,
            idempotency_key=idempotency_key,
            inspection_run_id=inspection_run_id,
            finding_id=finding_id,
            payload=payload,
        )

    def update_procore_writeback(
        self,
        writeback_id: int,
        *,
        status: str,
        procore_response: Optional[Dict[str, Any]] = None,
        resource_reference: Optional[Dict[str, Any]] = None,
    ) -> Optional[ProcoreWriteback]:
        return procore_writeback_store.update_procore_writeback(
            self.db,
            writeback_id,
            status=status,
            procore_response=procore_response,
            resource_reference=resource_reference,
        )

    def get_dashboard_stats(self) -> Dict[str, Any]:
        return catalog_placeholders.get_dashboard_stats()


def get_project_master_drawing(db: Session, project_id: int) -> Optional[Drawing]:
    """Resolve the project master; see :meth:`StorageService.get_project_master_drawing`."""
    return project_store.get_project_master_drawing(db, project_id)
