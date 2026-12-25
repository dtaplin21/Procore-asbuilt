"""Routes for Procore inspection AI sync, Cross-System RAG queries, discrepancies, and deep links."""

from __future__ import annotations
from errors import BadRequest, DrawingNotFound, NotFound, ProcoreNotConnected, ProjectNotFound

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ai.agents.discrepancy_agent import run_discrepancy_agent_for_company
from ai.agents.procore_inspection_agent import (
    parse_inspection_highlight,
    reconcile_markup_link,
    run_procore_inspection_agent_sync,
)
from ai.rag.procore_asbuilt_rag import retrieve_rag_context
from config import settings
from database import get_db
from models.drawing_markup import DrawingMarkup
from models.inspection_discrepancy import InspectionDiscrepancy
from models.models import Company, Drawing, ProcoreConnection, Project
from models.procore_inspection_link import (
    InspectionProcoreLink,
    ProcoreAccountInspection,
)
from models.rag_document import RagDocument

router = APIRouter(tags=["procore-inspection-links"])


class InspectionProcoreLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    projectId: Optional[int] = Field(default=None, validation_alias="project_id")
    drawingId: Optional[int] = Field(default=None, validation_alias="drawing_id")
    markupId: Optional[int] = Field(default=None, validation_alias="markup_id")
    appInspectionNumber: str = Field(validation_alias="app_inspection_number")
    procoreProjectId: Optional[str] = Field(default=None, validation_alias="procore_project_id")
    procoreInspectionId: Optional[str] = Field(
        default=None, validation_alias="procore_inspection_id"
    )
    procoreInspectionName: Optional[str] = Field(
        default=None, validation_alias="procore_inspection_name"
    )
    procoreUrl: Optional[str] = Field(default=None, validation_alias="procore_url")
    matchStatus: str = Field(validation_alias="match_status")
    matchConfidence: Optional[float] = Field(default=None, validation_alias="match_confidence")
    matchMethod: Optional[str] = Field(default=None, validation_alias="match_method")
    matchReason: Optional[str] = Field(default=None, validation_alias="match_reason")
    lastSyncedAt: datetime = Field(validation_alias="last_synced_at")


class InspectionDiscrepancyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    companyId: int = Field(validation_alias="company_id")
    projectId: Optional[int] = Field(default=None, validation_alias="project_id")
    drawingId: Optional[int] = Field(default=None, validation_alias="drawing_id")
    markupId: Optional[int] = Field(default=None, validation_alias="markup_id")
    procoreAccountInspectionId: Optional[int] = Field(
        default=None, validation_alias="procore_account_inspection_id"
    )
    appInspectionNumber: Optional[str] = Field(
        default=None, validation_alias="app_inspection_number"
    )
    discrepancyType: str = Field(validation_alias="discrepancy_type")
    severity: str
    title: str
    details: str
    asbuiltStatus: Optional[str] = Field(default=None, validation_alias="asbuilt_status")
    procoreStatus: Optional[str] = Field(default=None, validation_alias="procore_status")
    procoreUrl: Optional[str] = Field(default=None, validation_alias="procore_url")
    status: str
    detectedAt: datetime = Field(validation_alias="detected_at")
    updatedAt: datetime = Field(validation_alias="updated_at")


class RagQueryIn(BaseModel):
    query: str
    companyId: Optional[int] = None
    projectId: Optional[int] = None
    inspectionNumber: Optional[str] = None
    sourceSystems: Optional[list[str]] = None
    topK: int = Field(default=8, ge=1, le=25)


class RagSearchHitOut(BaseModel):
    id: int
    sourceSystem: str
    entityType: str
    entityId: str
    title: Optional[str] = None
    inspectionNumber: Optional[str] = None
    content: str
    metadata: Optional[dict[str, Any]] = None
    score: float


def _resolve_active_connection(
    db: Session,
    *,
    company_id: Optional[int] = None,
    project_id: Optional[int] = None,
) -> Optional[ProcoreConnection]:
    resolved_company_id = company_id
    if resolved_company_id is None and project_id is not None:
        proj = db.get(Project, project_id)
        if proj is not None:
            resolved_company_id = cast(int, proj.company_id)

    q = db.query(ProcoreConnection).filter(
        ProcoreConnection.is_active.is_(True),
        ProcoreConnection.revoked_at.is_(None),
    )
    if resolved_company_id is not None:
        q = q.filter(ProcoreConnection.company_id == resolved_company_id)
    return q.order_by(ProcoreConnection.updated_at.desc()).first()


@router.get(
    "/api/drawings/{drawing_id}/inspection-links",
    response_model=list[InspectionProcoreLinkOut],
)
async def list_drawing_inspection_links(
    drawing_id: int,
    db: Session = Depends(get_db),
):
    """Return Procore deep-link matches for highlighted inspection markups on a drawing."""
    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        raise DrawingNotFound(f"drawing {drawing_id} not found")

    project = db.get(Project, cast(int, drawing.project_id)) if drawing.project_id else None
    company_id = cast(Optional[int], project.company_id) if project is not None else None

    if company_id is not None:
        existing_markup_ids = {
            row[0]
            for row in db.query(InspectionProcoreLink.markup_id)
            .filter(
                InspectionProcoreLink.drawing_id == drawing_id,
                InspectionProcoreLink.markup_id.isnot(None),
            )
            .all()
        }
        markups = (
            db.query(DrawingMarkup)
            .filter(
                DrawingMarkup.drawing_id == drawing_id,
                DrawingMarkup.deleted_at.is_(None),
                DrawingMarkup.kind == "polyline",
            )
            .all()
        )
        missing = [
            m
            for m in markups
            if m.id not in existing_markup_ids and parse_inspection_highlight(m.label) is not None
        ]
        if missing:
            candidates = (
                db.query(ProcoreAccountInspection)
                .filter(ProcoreAccountInspection.company_id == company_id)
                .all()
            )
            for markup in missing:
                await reconcile_markup_link(
                    db,
                    markup=markup,
                    company_id=company_id,
                    project=project,
                    drawing=drawing,
                    candidates=candidates,
                )
            await run_discrepancy_agent_for_company(db, company_id=company_id)

    links = (
        db.query(InspectionProcoreLink)
        .filter(InspectionProcoreLink.drawing_id == drawing_id)
        .order_by(InspectionProcoreLink.id.asc())
        .all()
    )
    return links


@router.get(
    "/api/drawings/{drawing_id}/discrepancies",
    response_model=list[InspectionDiscrepancyOut],
)
def list_drawing_discrepancies(
    drawing_id: int,
    status: str = Query(default="open"),
    db: Session = Depends(get_db),
):
    """Return discrepancies detected by the Discrepancy Agent for a drawing."""
    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        raise DrawingNotFound(f"drawing {drawing_id} not found")

    q = db.query(InspectionDiscrepancy).filter(
        InspectionDiscrepancy.drawing_id == drawing_id
    )
    if status != "all":
        q = q.filter(InspectionDiscrepancy.status == status)
    return q.order_by(InspectionDiscrepancy.id.desc()).all()


@router.get(
    "/api/projects/{project_id}/discrepancies",
    response_model=list[InspectionDiscrepancyOut],
)
def list_project_discrepancies(
    project_id: int,
    status: str = Query(default="open"),
    db: Session = Depends(get_db),
):
    """Return all open discrepancies across a project (including missing As-Built highlights)."""
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectNotFound(f"project {project_id} not found")

    q = db.query(InspectionDiscrepancy).filter(
        InspectionDiscrepancy.project_id == project_id
    )
    if status != "all":
        q = q.filter(InspectionDiscrepancy.status == status)
    return q.order_by(InspectionDiscrepancy.id.desc()).all()


@router.post(
    "/api/discrepancies/{discrepancy_id}/resolve",
    response_model=InspectionDiscrepancyOut,
)
def resolve_discrepancy(
    discrepancy_id: int,
    db: Session = Depends(get_db),
):
    """Manually dismiss/resolve an open discrepancy so subsequent syncs do not recreate it."""
    row = db.get(InspectionDiscrepancy, discrepancy_id)
    if row is None:
        raise NotFound(f"discrepancy {discrepancy_id} not found")
    row.status = "dismissed"
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row


@router.post("/api/procore/rag/query", response_model=list[RagSearchHitOut])
async def query_cross_system_rag(
    body: RagQueryIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """Search the Cross-System RAG store across both Procore and Procore-Asbuilt."""
    from api.security import require_company_membership

    resolved_company_id = body.companyId
    if resolved_company_id is None and body.projectId is not None:
        proj = db.get(Project, body.projectId)
        if proj is not None:
            resolved_company_id = cast(int, proj.company_id)
    if resolved_company_id is None:
        if settings.auth_required:
            raise BadRequest("companyId or projectId is required.")
        conn = _resolve_active_connection(db)
        if conn is not None:
            resolved_company_id = cast(int, conn.company_id)
    if resolved_company_id is None:
        raise BadRequest("Could not resolve companyId for RAG query.")
    require_company_membership(request, db, resolved_company_id)

    hits = await retrieve_rag_context(
        db,
        company_id=resolved_company_id,
        query=body.query,
        inspection_number=body.inspectionNumber,
        source_systems=tuple(body.sourceSystems) if body.sourceSystems else None,
        top_k=body.topK,
    )
    return [
        RagSearchHitOut(
            id=h.doc.id,
            sourceSystem=h.doc.source_system,
            entityType=h.doc.entity_type,
            entityId=h.doc.entity_id,
            title=h.doc.title,
            inspectionNumber=h.doc.inspection_number,
            content=h.doc.content,
            metadata=h.doc.metadata_json,
            score=round(h.score, 4),
        )
        for h in hits
    ]


@router.post("/api/procore/inspection-sync")
async def trigger_procore_inspection_sync(
    request: Request,
    company_id: Optional[int] = Query(default=None),
    project_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run the Procore inspection AI agent, RAG indexer, and Discrepancy Agent immediately."""
    from api.security import require_company_membership

    if settings.auth_required and company_id is None and project_id is None:
        raise BadRequest("company_id or project_id is required.")
    conn = _resolve_active_connection(db, company_id=company_id, project_id=project_id)
    if conn is None:
        raise ProcoreNotConnected("No active Procore connection found. Connect your Procore account first.")

    resolved_company_id = cast(int, conn.company_id)
    require_company_membership(request, db, resolved_company_id)
    company = db.get(Company, resolved_company_id)
    procore_company_id = (
        cast(Optional[str], company.procore_company_id) if company is not None else None
    )

    return await run_procore_inspection_agent_sync(
        db,
        company_id=resolved_company_id,
        user_id=cast(str, conn.procore_user_id),
        procore_company_id=procore_company_id,
    )


@router.get("/api/procore/inspection-sync/status")
def get_procore_inspection_sync_status(
    request: Request,
    company_id: Optional[int] = Query(default=None),
    project_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return Procore inspection AI sync schedule, RAG index size, and discrepancy summary."""
    from api.security import require_company_membership

    if settings.auth_required and company_id is None and project_id is None:
        raise BadRequest("company_id or project_id is required.")
    conn = _resolve_active_connection(db, company_id=company_id, project_id=project_id)
    interval_hours = float(settings.procore_sync_interval_hours)
    resolved_for_auth = company_id
    if resolved_for_auth is None and project_id is not None:
        proj = db.get(Project, project_id)
        if proj is not None:
            resolved_for_auth = cast(int, proj.company_id)
    if resolved_for_auth is None and conn is not None:
        resolved_for_auth = cast(int, conn.company_id)
    if resolved_for_auth is not None:
        require_company_membership(request, db, resolved_for_auth)
    if conn is None:
        return {
            "connected": False,
            "companyId": company_id,
            "intervalHours": interval_hours,
            "lastSyncedAt": None,
            "nextSyncAt": None,
            "cachedInspectionsCount": 0,
            "ragDocumentsCount": 0,
            "openDiscrepanciesCount": 0,
            "linksMatched": 0,
            "linksUnmatched": 0,
        }

    resolved_company_id = cast(int, conn.company_id)
    last_synced = (
        db.query(func.max(ProcoreAccountInspection.synced_at))
        .filter(ProcoreAccountInspection.company_id == resolved_company_id)
        .scalar()
    )
    cached_count = (
        db.query(func.count(ProcoreAccountInspection.id))
        .filter(ProcoreAccountInspection.company_id == resolved_company_id)
        .scalar()
        or 0
    )
    rag_count = (
        db.query(func.count(RagDocument.id))
        .filter(RagDocument.company_id == resolved_company_id)
        .scalar()
        or 0
    )
    open_discrepancies = (
        db.query(func.count(InspectionDiscrepancy.id))
        .filter(
            InspectionDiscrepancy.company_id == resolved_company_id,
            InspectionDiscrepancy.status == "open",
        )
        .scalar()
        or 0
    )

    project_ids = [
        row[0]
        for row in db.query(Project.id).filter(Project.company_id == resolved_company_id).all()
    ]
    matched = 0
    unmatched = 0
    if project_ids:
        matched = (
            db.query(func.count(InspectionProcoreLink.id))
            .filter(
                InspectionProcoreLink.project_id.in_(project_ids),
                InspectionProcoreLink.match_status == "matched",
            )
            .scalar()
            or 0
        )
        unmatched = (
            db.query(func.count(InspectionProcoreLink.id))
            .filter(
                InspectionProcoreLink.project_id.in_(project_ids),
                InspectionProcoreLink.match_status != "matched",
            )
            .scalar()
            or 0
        )

    next_sync = None
    if last_synced is not None:
        dt = last_synced if last_synced.tzinfo else last_synced.replace(tzinfo=timezone.utc)
        next_sync = (dt + timedelta(hours=interval_hours)).isoformat()
        last_synced_iso = dt.isoformat()
    else:
        last_synced_iso = None

    return {
        "connected": True,
        "companyId": resolved_company_id,
        "intervalHours": interval_hours,
        "lastSyncedAt": last_synced_iso,
        "nextSyncAt": next_sync,
        "cachedInspectionsCount": int(cached_count),
        "ragDocumentsCount": int(rag_count),
        "openDiscrepanciesCount": int(open_discrepancies),
        "linksMatched": int(matched),
        "linksUnmatched": int(unmatched),
    }
