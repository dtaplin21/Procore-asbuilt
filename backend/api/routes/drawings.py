from errors import BadRequest, Conflict, DrawingNotFound, InspectionRunNotFound, NotFound, UploadInvalid
from typing import List, Optional, cast

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from api.dependencies import get_db, get_idempotency_key
from models.models import Drawing
from models.schemas import (
    DrawingIndexStatusResponse,
    DrawingOverlayResponse,
    DrawingReindexResponse,
    DrawingResponse,
    DrawingSummary,
    DrawingSurveyPointListResponse,
    DrawingTextElementListResponse,
    EvidenceContextMatch,
    EvidenceContextResponse,
    EvidenceMatchReason,
    EvidenceRecordResponse,
    EvidenceDrawingLinkResponse,
    DrawingCatalogResponse,
    ProjectDrawingsListResponse,
)
from config import settings
from services.drawing_index_jobs import enqueue_drawing_index_job
from services.overlay_index_binding import overlay_response_for_index
from services.drawing_index_api import (
    drawing_index_status_response,
    list_drawing_survey_points,
    list_drawing_text_elements,
)
from services.drawing_render_jobs import enqueue_drawing_render_job
from services.drawings import DrawingService
from services.storage import StorageService
from services.evidence_retrieval import EvidenceRetrievalService
from services.file_storage import (
    get_file_path,
    read_and_validate_upload,
    save_upload_from_bytes,
    sha256_bytes,
)
from services.idempotency import (
    begin_idempotent_operation,
    fail_idempotent_operation,
    finish_idempotent_operation,
)
from fastapi.responses import FileResponse

router = APIRouter(tags=["drawings"])



@router.post("/api/projects/{project_id}/drawings", response_model=DrawingResponse)
async def upload_drawing(
    project_id: int,
    file: UploadFile = File(...),
    idempotency_key: str = Depends(get_idempotency_key),
    db: Session = Depends(get_db),
) -> DrawingResponse:
    """
    POST /api/projects/{project_id}/drawings

    Upload a drawing file and persist metadata. Every upload becomes the project master sheet.
    """
    if not file.filename:
        raise UploadInvalid("Missing filename")

    file_bytes, content_type, original_name = read_and_validate_upload(file, category="drawings")
    checksum = sha256_bytes(file_bytes)
    source = "upload"

    request_fingerprint = {
        "project_id": project_id,
        "checksum": checksum,
        "source": source,
    }
    scope = f"drawing_upload:{project_id}:{source}"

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
            return DrawingResponse(**cached_resp)
        if row_status == "in_progress":
            raise Conflict("Request already in progress")
        from services.idempotency import reject_failed_replay

        reject_failed_replay(row_status)

    try:
        storage_key = save_upload_from_bytes(
            file_bytes, project_id, category="drawings", content_type=content_type, original_name=original_name
        )

        service = StorageService(db)
        drawing = service.create_drawing(
            project_id=project_id,
            source=source,
            name=original_name,
            storage_key=storage_key,
            content_type=content_type,
            page_count=None,
        )

        response = DrawingResponse.model_validate(drawing)
        response_data = response.model_dump(mode="json")
        response_data["file_url"] = f"/api/projects/{project_id}/drawings/{cast(int, drawing.id)}/file"

        enqueue_drawing_render_job(db, project_id, cast(int, drawing.id))

        finish_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload=response_data,
            resource_reference={"drawing_id": cast(int, drawing.id)},
        )
        return DrawingResponse(**response_data)
    except Exception as exc:
        fail_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload={"error": str(exc)},
        )
        raise


@router.get(
    "/api/projects/{project_id}/drawings",
    response_model=ProjectDrawingsListResponse,
)
def list_drawings(
    project_id: int,
    db: Session = Depends(get_db),
):
    """
    GET /api/projects/{project_id}/drawings
    List all drawings for a project. Returns workspace-ready candidates with camelCase fields.
    """
    service = DrawingService(db)
    return service.list_project_drawings(project_id=project_id)


@router.get(
    "/api/projects/{project_id}/drawings/catalog",
    response_model=DrawingCatalogResponse,
)
def catalog_drawings(
    project_id: int,
    q: Optional[str] = Query(None, max_length=80),
    limit: int = Query(40, ge=1, le=100),
    offset: int = Query(0, ge=0),
    order: str = Query(
        "uploaded_desc",
        pattern="^(uploaded_asc|uploaded_desc)$",
        description="uploaded_asc is first uploaded to last. uploaded_desc is last uploaded to first.",
    ),
    db: Session = Depends(get_db),
) -> DrawingCatalogResponse:
    """Page drawings in a project by upload date. The first rows are the newest uploads."""
    service = DrawingService(db)
    payload = service.catalog_project_drawings(
        project_id,
        query=q,
        limit=limit,
        offset=offset,
        order=order,
    )
    return DrawingCatalogResponse(**payload)


@router.get("/api/projects/{project_id}/drawings/{drawing_id}", response_model=DrawingResponse)
def get_drawing(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
) -> DrawingResponse:
    """
    GET /api/projects/{project_id}/drawings/{drawing_id}
    Get a specific drawing by ID.
    """
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")
    return DrawingResponse.model_validate(drawing)


@router.get(
    "/api/projects/{project_id}/drawings/{drawing_id}/index-status",
    response_model=DrawingIndexStatusResponse,
)
def get_drawing_index_status(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
) -> DrawingIndexStatusResponse:
    """Return master drawing auto-index status, stats, scale, and errors."""
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")
    return drawing_index_status_response(drawing)


@router.post(
    "/api/projects/{project_id}/drawings/{drawing_id}/reindex",
    response_model=DrawingReindexResponse,
)
def reindex_drawing(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
) -> DrawingReindexResponse:
    """Enqueue a manual re-index after legend updates or failed runs."""
    if not settings.drawing_index_enabled:
        raise BadRequest("Drawing index is disabled")

    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    if cast(str, drawing.processing_status) != "ready":
        raise Conflict("Drawing render is not ready; wait for processing to finish")

    job = enqueue_drawing_index_job(db, project_id=project_id, drawing_id=drawing_id)
    drawing.index_status = "pending"  # type: ignore[assignment]
    drawing.index_error = None  # type: ignore[assignment]
    db.commit()

    return DrawingReindexResponse(
        job_id=cast(int, job.id),
        index_status="pending",
    )


@router.get(
    "/api/projects/{project_id}/drawings/{drawing_id}/text-elements",
    response_model=DrawingTextElementListResponse,
)
def list_drawing_text_elements_route(
    project_id: int,
    drawing_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(500, ge=1, le=500),
    db: Session = Depends(get_db),
) -> DrawingTextElementListResponse:
    """Debug/admin listing of OCR text elements for a master drawing page."""
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    items, total = list_drawing_text_elements(
        db,
        master_drawing_id=drawing_id,
        page=page,
        limit=limit,
    )
    return DrawingTextElementListResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
    )


@router.get(
    "/api/projects/{project_id}/drawings/{drawing_id}/survey-points",
    response_model=DrawingSurveyPointListResponse,
)
def list_drawing_survey_points_route(
    project_id: int,
    drawing_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(500, ge=1, le=500),
    db: Session = Depends(get_db),
) -> DrawingSurveyPointListResponse:
    """Debug listing of indexed N/E survey points for coordinate matching."""
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    items, total = list_drawing_survey_points(
        db,
        drawing_id=drawing_id,
        page=page,
        limit=limit,
    )
    return DrawingSurveyPointListResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
    )


@router.get(
    "/api/projects/{project_id}/drawings/{drawing_id}/evidence-context",
    response_model=EvidenceContextResponse,
)
def get_drawing_evidence_context(
    project_id: int,
    drawing_id: int,
    limit: int = Query(15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> EvidenceContextResponse:
    """
    GET /api/projects/{project_id}/drawings/{drawing_id}/evidence-context

    Return ranked evidence matches for a drawing using direct links, discipline overlap, and revision timing.
    """
    retrieval = EvidenceRetrievalService(db)
    result = retrieval.get_context_for_drawing(project_id, drawing_id, limit=limit)
    if result is None:
        raise DrawingNotFound("Drawing not found")

    drawing_response = DrawingResponse.model_validate(result.drawing).model_copy(
        update={
            "file_url": f"/api/projects/{project_id}/drawings/{drawing_id}/file",
        }
    )
    matches: List[EvidenceContextMatch] = []
    for match in result.matches:
        evidence_schema = EvidenceRecordResponse.model_validate(match.evidence)
        link_schemas = [
            EvidenceDrawingLinkResponse.model_validate(link) for link in match.direct_links
        ]
        reason_schemas = [
            EvidenceMatchReason(
                reason=reason["reason"],
                weight=reason["weight"],
                details=reason.get("details"),
            )
            for reason in match.reasons
        ]
        matches.append(
            EvidenceContextMatch(
                evidence=evidence_schema,
                score=match.score,
                reasons=reason_schemas,
                direct_links=link_schemas,
                discipline_overlap=match.discipline_overlap,
                revision_proximity_days=match.revision_proximity_days,
            )
        )

    return EvidenceContextResponse(drawing=drawing_response, matches=matches)


@router.get("/api/projects/{project_id}/drawings/{drawing_id}/file", response_class=FileResponse)
def download_drawing_file(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
) -> FileResponse:
    """Download the file bytes for a drawing, verifying project scope."""
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    storage_key = cast(Optional[str], drawing.storage_key)
    if not storage_key:
        raise NotFound("File not available")

    path = get_file_path(storage_key)
    if not path.exists():
        raise NotFound("File missing on disk")

    content_type = cast(Optional[str], drawing.content_type) or "application/octet-stream"
    name = cast(str, drawing.name)
    return FileResponse(
        path,
        media_type=content_type,
        filename=name,
    )


@router.get(
    "/api/projects/{project_id}/drawings/{drawing_id}/overlays",
    response_model=List[DrawingOverlayResponse],
)
def list_drawing_overlays(
    project_id: int,
    drawing_id: int,
    inspection_run_id: Optional[int] = Query(None, description="Filter by inspection run"),
    db: Session = Depends(get_db),
) -> List[DrawingOverlayResponse]:
    """
    GET /api/projects/{project_id}/drawings/{drawing_id}/overlays

    List overlays for a drawing (master drawing). Sorted by created_at desc.
    Optional filter: inspection_run_id.
    """
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    if inspection_run_id is not None:
        run = service.get_inspection_run(project_id, inspection_run_id)
        if run is None or int(run.master_drawing_id) != int(drawing_id):
            raise InspectionRunNotFound("Inspection run not found")

    overlays = service.list_drawing_overlays(
        master_drawing_id=drawing_id,
        inspection_run_id=inspection_run_id,
    )
    indexed_at = getattr(drawing, "indexed_at", None)
    return [overlay_response_for_index(overlay, indexed_at) for overlay in overlays]
