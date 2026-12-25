from errors import AppError, BadRequest, Conflict, DomainValidationError, InspectionRunNotFound, NotFound, ProjectNotFound, UploadInvalid, stored_failure
from typing import List, Optional, Any, cast
import json
import logging

from fastapi import APIRouter, UploadFile, File, Form, Query, Depends
from sqlalchemy.orm import Session

from api.dependencies import get_db, get_idempotency_key
from models.models import EvidenceRecord, InspectionRun, Project
from models.schemas import (
    EvidenceRecordResponse,
    EvidenceListResponse,
    InspectionRunEvidenceUploadResponse,
)
from services.evidence_document_extraction import (
    InspectionMatchEnqueueContext,
    ingest_evidence_document_extraction,
    ingest_evidence_upload_only,
)
from services.evidence_file_storage import (
    evidence_storage_dir,
    save_upload,
    storage_key_from_path,
)
from services.file_storage import get_file_path, read_and_validate_upload, save_upload_from_bytes, sha256_bytes
from services.idempotency import (
    begin_idempotent_operation,
    fail_idempotent_operation,
    finish_idempotent_operation,
)
from services.master_drawing_index_readiness import get_master_drawing_index_readiness
from services.drawing_index_jobs import maybe_enqueue_drawing_index_job
from services.region_index_loader import build_region_index
from services.storage import StorageService
from fastapi.responses import FileResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["evidence"])


def _maybe_trigger_run_completion(db: Session, run: InspectionRun) -> None:
    """Extension point (PR3 §3.3): update run status when evidence pipeline completes."""
    # Intentionally left as a no-op until run-completion rules are defined centrally.
    _ = (db, run)


def _fail_inspection_run_on_upload_error(
    storage: StorageService,
    run_id: int,
    message: str,
) -> None:
    """Mark in-flight runs failed so queued orphans do not block future uploads."""
    run = storage.db.query(InspectionRun).filter(InspectionRun.id == run_id).first()
    if run is None:
        return

    status = str(getattr(run, "status", "") or "").lower()
    if status not in ("queued", "processing"):
        return

    trimmed = message.strip() or "Evidence upload failed"
    storage.update_inspection_run_status(
        run_id,
        "failed",
        error_message=stored_failure("JOB_FAILED", trimmed[:500]),
    )


@router.post(
    "/api/projects/{project_id}/inspections/runs/{inspection_run_id}/evidence",
    response_model=InspectionRunEvidenceUploadResponse,
)
async def upload_inspection_run_evidence(
    project_id: int,
    inspection_run_id: int,
    file: UploadFile = File(...),
    idempotency_key: str = Depends(get_idempotency_key),
    db: Session = Depends(get_db),
) -> InspectionRunEvidenceUploadResponse:
    """Upload evidence against an inspection run; file indexing runs in the worker."""
    storage = StorageService(db)
    if storage.get_project(project_id) is None:
        raise ProjectNotFound("Project not found")

    run = (
        db.query(InspectionRun)
        .filter(
            InspectionRun.id == inspection_run_id,
            InspectionRun.project_id == project_id,
        )
        .with_for_update()
        .first()
    )
    if run is None:
        raise InspectionRunNotFound("Inspection run not found")

    master_drawing_id = cast(int, run.master_drawing_id)
    run_id = cast(int, run.id)
    index_readiness = get_master_drawing_index_readiness(db, master_drawing_id)

    existing_evidence_id = cast(Optional[int], getattr(run, "evidence_id", None))
    if existing_evidence_id is not None:
        region_load = build_region_index(db, master_drawing_id)
        return InspectionRunEvidenceUploadResponse(
            evidence_id=existing_evidence_id,
            overlays_created=0,
            unresolved_count=0,
            untagged_region_count=region_load.untagged_region_count,
            overlay_ids=[],
            master_index_status=index_readiness.upload_response_status,
            master_index_ready=index_readiness.is_ready_for_matching,
        )

    idem_row = None
    try:
        if not file.filename:
            raise UploadInvalid("Missing filename")

        file_bytes, content_type, original_name = read_and_validate_upload(
            file, category="evidence"
        )
        if not file_bytes:
            raise UploadInvalid("Uploaded file is empty.")

        checksum = sha256_bytes(file_bytes)
        request_fingerprint = {
            "project_id": project_id,
            "inspection_run_id": inspection_run_id,
            "checksum": checksum,
        }
        scope = f"inspection_run_evidence:{project_id}:{inspection_run_id}"
        idem_row, should_execute = begin_idempotent_operation(
            db,
            scope=scope,
            idempotency_key=idempotency_key,
            request_payload=request_fingerprint,
            ttl_minutes=60,
        )
        if not should_execute:
            row_status = getattr(idem_row, "status", None)
            cached_resp = dict(getattr(idem_row, "response_payload", None) or {})
            if row_status == "completed" and cached_resp:
                return InspectionRunEvidenceUploadResponse(**cached_resp)
            if row_status == "in_progress":
                raise Conflict("Request already in progress")
            from services.idempotency import reject_failed_replay

            reject_failed_replay(row_status)

        saved_path = save_upload(
            original_name,
            file_bytes,
            storage_root=evidence_storage_dir(project_id),
        )

        storage_key = storage_key_from_path(saved_path)

        evidence = storage.create_evidence_record(
            project_id=project_id,
            type="inspection_doc",
            trade=None,
            spec_section=None,
            title=original_name,
            storage_key=storage_key,
            content_type=content_type,
            text_content=None,
            meta={"inspectionRunId": inspection_run_id, "checksum": checksum},
        )
        evidence_id = cast(int, evidence.id)

        setattr(run, "evidence_id", evidence_id)
        db.commit()
        db.refresh(run)

        if not index_readiness.is_ready_for_matching:
            maybe_enqueue_drawing_index_job(db, project_id=project_id, drawing_id=master_drawing_id)

        upload_ok = ingest_evidence_upload_only(
            db,
            evidence_id=evidence_id,
            file_path=str(saved_path),
            match_context=InspectionMatchEnqueueContext(
                project_id=project_id,
                master_drawing_id=master_drawing_id,
                page=1,
                inspection_run_id=inspection_run_id,
            ),
        )
        if not upload_ok:
            raise DomainValidationError("Could not read the uploaded evidence file. It may be "
                    "corrupted, password-protected, or an unsupported format.")

        region_load = build_region_index(db, master_drawing_id)

        storage.update_inspection_run_status(run_id, "processing")

        if region_load.untagged_region_count > 0:
            logger.info(
                "Drawing %s has %d untagged regions — tag with inspection_type_tags/location_tags.",
                master_drawing_id,
                region_load.untagged_region_count,
            )

        _maybe_trigger_run_completion(db, run)

        response = InspectionRunEvidenceUploadResponse(
            evidence_id=evidence_id,
            overlays_created=0,
            unresolved_count=0,
            untagged_region_count=region_load.untagged_region_count,
            overlay_ids=[],
            master_index_status=index_readiness.upload_response_status,
            master_index_ready=index_readiness.is_ready_for_matching,
        )
        finish_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload=response.model_dump(mode="json"),
            resource_reference={"evidence_id": evidence_id, "inspection_run_id": run_id},
        )
        return response
    except AppError as exc:
        if idem_row is not None:
            fail_idempotent_operation(
                db,
                row_id=cast(int, idem_row.id),
                response_payload={"error": exc.message},
            )
        _fail_inspection_run_on_upload_error(storage, run_id, exc.message)
        raise
    except Exception:
        if idem_row is not None:
            fail_idempotent_operation(
                db,
                row_id=cast(int, idem_row.id),
                response_payload={"error": "Evidence upload failed"},
            )
        _fail_inspection_run_on_upload_error(storage, run_id, "Evidence upload failed")
        raise


@router.post("/api/projects/{project_id}/evidence", response_model=EvidenceRecordResponse)
async def upload_evidence(
    project_id: int,
    file: UploadFile = File(...),
    type: str = Form(...),
    title: Optional[str] = Form(None),
    trade: Optional[str] = Form(None),
    spec_section: Optional[str] = Form(None),
    meta: Optional[str] = Form(None),
    idempotency_key: str = Depends(get_idempotency_key),
    db: Session = Depends(get_db),
):
    """Upload evidence record (photo, video, document, spec, etc.) for a project.
    
    Form Fields:
    - file: multipart file (required)
    - type: 'spec' or 'inspection_doc' (required)
    - title: display name for evidence (optional, defaults to filename)
    - trade: e.g., 'HVAC', 'Electrical' (optional)
    - spec_section: e.g., '15830 - HVAC Controls' (optional)
    - meta: JSON string with custom metadata (optional)
    
    Returns: EvidenceRecordResponse with file_url for download
    """
    if not file.filename:
        raise UploadInvalid("Missing filename")

    type_lower = type.strip().lower() if type else None
    if type_lower not in ("spec", "inspection_doc"):
        raise BadRequest("type must be 'spec' or 'inspection_doc'")

    file_bytes, content_type, original_name = read_and_validate_upload(file, category="evidence")
    checksum = sha256_bytes(file_bytes)

    request_fingerprint = {
        "project_id": project_id,
        "checksum": checksum,
        "type": type_lower,
    }
    scope = f"evidence_upload:{project_id}:{type_lower}"

    idem_row, should_execute = begin_idempotent_operation(
        db,
        scope=scope,
        idempotency_key=idempotency_key,
        request_payload=request_fingerprint,
        ttl_minutes=60,
    )

    if not should_execute:
        row_status = getattr(idem_row, "status", None)
        cached_resp = dict(getattr(idem_row, "response_payload", None) or {})
        if row_status == "completed" and cached_resp:
            return EvidenceRecordResponse(**cached_resp)
        if row_status == "in_progress":
            raise Conflict("Request already in progress")
        from services.idempotency import reject_failed_replay

        reject_failed_replay(row_status)

    try:
        proj = db.query(Project).filter(Project.id == project_id).first()
        if not proj:
            raise ProjectNotFound("Project not found")

        storage_key = save_upload_from_bytes(
            file_bytes, project_id, category="evidence", content_type=content_type, original_name=original_name
        )

        parsed_meta: Optional[dict] = None
        if meta:
            try:
                parsed_meta = json.loads(meta)
            except json.JSONDecodeError:
                raise BadRequest("Invalid meta JSON")

        evidence_title = title if title else original_name

        service = StorageService(db)
        evidence = service.create_evidence_record(
            project_id=project_id,
            type=type_lower,
            trade=trade.strip() if trade else None,
            spec_section=spec_section.strip() if spec_section else None,
            title=evidence_title,
            storage_key=storage_key,
            content_type=content_type,
            text_content=None,
            meta=parsed_meta,
        )

        if type_lower == "inspection_doc":
            ingest_evidence_document_extraction(
                db,
                evidence_id=cast(int, evidence.id),
                file_path=get_file_path(storage_key),
            )

        evidence.file_url = f"/api/projects/{project_id}/evidence/{cast(int, evidence.id)}/file"
        db.commit()
        db.refresh(evidence)

        response_data = EvidenceRecordResponse.model_validate(evidence).model_dump(mode="json")
        response_data["file_url"] = f"/api/projects/{project_id}/evidence/{cast(int, evidence.id)}/file"
        finish_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload=response_data,
            resource_reference={"evidence_id": cast(int, evidence.id)},
        )
        return EvidenceRecordResponse(**response_data)
    except Exception as exc:
        fail_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload={"error": str(exc)},
        )
        raise


@router.get("/api/projects/{project_id}/evidence", response_model=EvidenceListResponse)
def list_evidence(
    project_id: int,
    type: Optional[str] = Query(default=None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """List evidence records for a project with pagination (limit, offset).
    
    - Metadata comes from database, no filesystem reads
    - Optionally filter by type (e.g., ?type=spec)
    - Returns evidence sorted by creation date (newest first)
    
    Query Parameters:
    - type: optional filter by evidence type ('spec' or 'inspection_doc')
    - limit, offset: pagination
    """
    # Verify project exists
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise ProjectNotFound("Project not found")

    service = StorageService(db)
    type_param = type.strip().lower() if type else None
    evidence_list, total = service.list_evidence_records(
        project_id, type=type_param, limit=limit, offset=offset
    )

    # Set file_url on each record
    for evidence in evidence_list:
        evidence.file_url = f"/api/projects/{project_id}/evidence/{evidence.id}/file"

    db.commit()

    items = [EvidenceRecordResponse.model_validate(e) for e in evidence_list]
    return EvidenceListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/api/projects/{project_id}/evidence/{evidence_id}", response_model=EvidenceRecordResponse)
def get_evidence(
    project_id: int,
    evidence_id: int,
    db: Session = Depends(get_db),
):
    """Get metadata for a specific evidence record.
    
    - Metadata comes from database, no filesystem reads
    - Returns evidence details including file_url
    """
    service = StorageService(db)
    evidence = service.get_evidence_record(project_id, evidence_id)
    
    if not evidence:
        raise NotFound("Evidence not found")
    
    # Set file_url to point to /file endpoint
    evidence.file_url = f"/api/projects/{project_id}/evidence/{evidence.id}/file"
    db.commit()

    return evidence


@router.get("/api/projects/{project_id}/evidence/{evidence_id}/file", response_class=FileResponse)
def download_evidence_file(
    project_id: int,
    evidence_id: int,
    db: Session = Depends(get_db),
):
    """Secure file download for an evidence record.

    Flow:
    - Load evidence via StorageService.get_evidence_record(project_id, evidence_id)
    - If not found -> 404
    - Resolve on-disk path via get_file_path(evidence.storage_key)
    - Return FileResponse(path, media_type=..., filename=evidence.title)
    """
    service = StorageService(db)
    evidence = service.get_evidence_record(project_id, evidence_id)
    if not evidence:
        raise NotFound("Evidence not found")

    storage_key = cast(Optional[str], evidence.storage_key)
    if not storage_key:
        raise NotFound("No file available")

    path = get_file_path(storage_key)
    if not path.exists():
        raise NotFound("File missing on disk")

    content_type = cast(Optional[str], evidence.content_type) or "application/octet-stream"
    filename = cast(Optional[str], evidence.title) or "download"
    return FileResponse(
        path,
        media_type=content_type,
        filename=filename,
    )