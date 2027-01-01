from errors import DrawingNotFound, Forbidden, NotFound, ProjectNotFound
from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse

from sqlalchemy.orm import Session
from typing import List, Optional, cast

from api.dependencies import get_db
from api.security import company_ids_for_user, require_company_role
from config import settings
from services.drawing_workspace import drawing_file_api_path, serialize_drawing_for_workspace
from services.drawing_render_jobs import enqueue_drawing_render_job
from services.drawing_deletion import cleanup_drawing_files, delete_drawing_record
from services.storage import StorageService
from models.schemas import (
    LocalProjectCreate,
    ProjectResponse,
    ProjectListResponse,
    DashboardSummaryResponse,
    DrawingCatalogResponse,
    DrawingResponse,
    DrawingSummary,
    DrawingDeleteSummaryResponse,
    DrawingWorkspaceDrawingResponse,
    JobListResponse,
    ProjectDrawingsResponse,
)
from models.models import Drawing, Project
from services.file_storage import save_upload, get_file_path

router = APIRouter(prefix="/api/projects", tags=["projects"])

@router.get("", response_model=ProjectListResponse)
async def get_projects(
    request: Request,
    company_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """List projects with pagination (limit, offset)."""
    company_ids = None
    if settings.auth_required:
        user = getattr(request.state, "user", None) or {}
        uid = user.get("id") if isinstance(user, dict) else None
        allowed = company_ids_for_user(db, int(uid)) if isinstance(uid, int) else []
        if company_id is not None and company_id not in allowed:
            raise Forbidden("You don't have access to this.")
        if company_id is None:
            company_ids = allowed
    storage = StorageService(db)
    items, total = storage.get_projects(
        company_id=company_id, limit=limit, offset=offset, company_ids=company_ids
    )
    return ProjectListResponse(
        items=[ProjectResponse.model_validate(p) for p in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(
    body: LocalProjectCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    """Create an empty project. Master and inspection files are imported later."""
    storage = StorageService(db)
    if settings.auth_required:
        user = getattr(request.state, "user", None) or {}
        uid = user.get("id") if isinstance(user, dict) else None
        allowed = company_ids_for_user(db, int(uid)) if isinstance(uid, int) else []
        if not allowed:
            raise Forbidden("You don't have access to this.")
        company_id = body.company_id if body.company_id is not None else allowed[0]
        if company_id not in allowed:
            raise Forbidden("You don't have access to this.")
        project = storage.create_project_for_company(body.name, company_id)
        return project
    project = storage.create_local_project(body.name)
    return project


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(project_id: int, db: Session = Depends(get_db)):
    storage = StorageService(db)
    project = storage.get_project(project_id)
    if not project:
        raise ProjectNotFound("Project not found")
    return project


@router.get("/{project_id}/dashboard/summary", response_model=DashboardSummaryResponse)
async def get_project_dashboard_summary(
    project_id: int,
    user_id: Optional[str] = Query(None),
    current_drawing_id: Optional[int] = Query(
        None,
        alias="currentDrawingId",
        description="Optional master drawing id for workspace context in the summary payload.",
    ),
    db: Session = Depends(get_db),
):
    """Return a high‑level dashboard summary for a given project.

    * ``project_id`` is required and used to look up the project in storage.
    * ``user_id`` is optional and, when provided, is passed through to
      :class:`~services.storage.StorageService.get_project_dashboard_summary`
      so that the service can return an active Procore company context if the
      user has an active connection.
    * ``currentDrawingId`` optionally selects a master drawing for ``current_drawing`` in
      the response. Inspection coverage KPIs are project-scoped (canonical master +
      complete inspection runs). High-severity diff risk is global across active projects.

    The storage method will return an empty dict if the project does not
    exist; we translate that into an HTTP 404 so clients can react
    appropriately.
    """

    storage = StorageService(db)
    summary = storage.get_project_dashboard_summary(
        project_id=project_id,
        procore_user_id=user_id,
        current_drawing_id=current_drawing_id,
    )

    if not summary:
        # storage returns an empty dict when no project is found
        raise ProjectNotFound("Project not found")

    return summary


@router.get("/{project_id}/jobs", response_model=JobListResponse)
def get_project_jobs(
    project_id: int,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    storage = StorageService(db)
    project = storage.get_project(project_id)
    if project is None:
        raise ProjectNotFound("Project not found")

    jobs = storage.get_project_jobs(project_id=project_id, status=status)
    return {"jobs": jobs}


@router.post("/{project_id}/drawings", response_model=DrawingResponse)
async def upload_project_drawing(
    project_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Upload a drawing file for a project.

    Validates file type and size, saves to disk, creates a DB row, and sets it as master.
    """
    # Verify project exists
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise ProjectNotFound("Project not found")

    storage_key, content_type, original_name = save_upload(file, project_id, category="drawings")

    service = StorageService(db)
    drawing = service.create_drawing(
        project_id=project_id,
        source="upload",
        name=original_name,
        storage_key=storage_key,
        content_type=content_type,
        page_count=None,
    )
    
    # Set file_url to point to the /file route (will be implemented in next step)
    setattr(drawing, "file_url", f"/api/projects/{project_id}/drawings/{cast(int, drawing.id)}/file")
    db.commit()
    db.refresh(drawing)

    # Enqueue async render job for PDF/image rendition generation
    enqueue_drawing_render_job(db, project_id, cast(int, drawing.id))

    return DrawingResponse.model_validate(drawing)


@router.get("/{project_id}/drawings", response_model=ProjectDrawingsResponse)
def list_project_drawings(
    project_id: int,
    db: Session = Depends(get_db),
):
    """List master sheets for a project.

    - Metadata comes from database, no filesystem reads
    - Returns drawings with camelCase fields for workspace/sub-drawing selection
    - Inspection documents and linked evidence sheets are omitted
    - Response shape: { drawings: [...] }
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise ProjectNotFound("Project not found")

    service = StorageService(db)
    drawings = service.list_master_drawings(project_id)

    result = []
    for d in drawings:
        item = DrawingSummary.model_validate(d)
        if not item.file_url:
            item = item.model_copy(
                update={
                    "file_url": f"/api/projects/{project_id}/drawings/{d.id}/file"
                }
            )
        result.append(item)

    return ProjectDrawingsResponse(drawings=result)


@router.delete("/{project_id}/drawings/{drawing_id}", status_code=204)
def delete_project_drawing(
    project_id: int,
    drawing_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Hard-delete a drawing. File cleanup continues after the response is sent."""
    storage = StorageService(db)
    project = storage.get_project(project_id)
    if project is None:
        raise ProjectNotFound("Project not found", details={"project_id": project_id})
    require_company_role(request, db, int(project.company_id), {"admin"})
    cleanup = delete_drawing_record(db, project_id, drawing_id)
    background_tasks.add_task(cleanup_drawing_files, cleanup)


@router.get(
    "/{project_id}/drawings/{drawing_id}/delete-summary",
    response_model=DrawingDeleteSummaryResponse,
)
def get_project_drawing_delete_summary(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
):
    """Row counts and master context for delete confirmation UIs (read-only)."""
    storage = StorageService(db)
    project = storage.get_project(project_id)
    if project is None:
        raise ProjectNotFound("Project not found")
    impact = storage.get_drawing_deletion_impact(project_id, drawing_id)
    master_raw = getattr(project, "master_drawing_id", None)
    master_drawing_id = int(master_raw) if master_raw is not None else None
    is_canonical = (
        master_drawing_id is not None and master_drawing_id == drawing_id
    )
    return DrawingDeleteSummaryResponse(
        alignments_count=impact.alignments_count,
        diffs_count=impact.diffs_count,
        regions_count=impact.regions_count,
        overlays_count=impact.overlays_count,
        findings_with_drawing_count=impact.findings_with_drawing_count,
        evidence_links_count=impact.evidence_links_count,
        is_canonical_master=is_canonical,
        master_drawing_id=master_drawing_id,
    )


@router.get(
    "/{project_id}/drawings/catalog",
    response_model=DrawingCatalogResponse,
)
def catalog_project_drawings(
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
    """Page master sheets in a project by upload date. Registered before /{drawing_id}."""
    from services.drawings import DrawingService

    payload = DrawingService(db).catalog_project_drawings(
        project_id,
        query=q,
        limit=limit,
        offset=offset,
        order=order,
    )
    return DrawingCatalogResponse(**payload)


@router.get(
    "/{project_id}/drawings/{drawing_id}",
    response_model=DrawingWorkspaceDrawingResponse,
)
def get_project_drawing(
    project_id: int,
    drawing_id: int,
    page: int = Query(1, ge=1, description="Active page for rendered image URL"),
    db: Session = Depends(get_db),
):
    """Get metadata for a specific drawing (rendition-aware workspace payload).

    - Prefers rendered page image URL when rendition is ready; falls back to source file
    - Returns drawing details including fileUrl, sourceFileUrl, widthPx, heightPx
    """
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)

    if not drawing:
        raise DrawingNotFound("Drawing not found")

    serialized = serialize_drawing_for_workspace(db, drawing, active_page=page)
    return DrawingWorkspaceDrawingResponse(
        id=serialized["id"],
        name=serialized["name"],
        file_url=serialized["fileUrl"],
        source_file_url=serialized["sourceFileUrl"],
        page_count=serialized["pageCount"],
        active_page=serialized["activePage"],
        width_px=serialized.get("widthPx"),
        height_px=serialized.get("heightPx"),
        processing_status=serialized.get("processingStatus", "pending"),
        processing_error=serialized.get("processingError"),
        index_status=serialized.get("indexStatus"),
        index_error=serialized.get("indexError"),
        scale_json=serialized.get("scaleJson"),
        index_stats_json=serialized.get("indexStatsJson"),
        project_id=serialized.get("projectId"),
        source=serialized.get("source"),
    )


@router.get(
    "/{project_id}/drawings/{drawing_id}/download",
    response_class=FileResponse,
)
def download_project_drawing(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
):
    # ensure the requested drawing belongs to the project
    drawing = (
        db.query(Drawing)
        .filter(Drawing.id == drawing_id, Drawing.project_id == project_id)
        .first()
    )
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    storage_key = cast(Optional[str], drawing.storage_key)
    if not storage_key:
        raise NotFound("No file available")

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


@router.get("/{project_id}/drawings/{drawing_id}/file", response_class=FileResponse)
def download_project_drawing_file(
    project_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
):
    """Secure file download for a drawing. Returns file bytes with correct content-type.

    Flow:
    - Load drawing via StorageService.get_drawing(project_id, drawing_id)
    - If not found -> 404
    - Resolve on-disk path via get_file_path(drawing.storage_key)
    - Return FileResponse(path, media_type=..., filename=drawing.name)
    """
    service = StorageService(db)
    drawing = service.get_drawing(project_id, drawing_id)
    if not drawing:
        raise DrawingNotFound("Drawing not found")

    storage_key = cast(Optional[str], drawing.storage_key)
    if not storage_key:
        raise NotFound("No file available")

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
