"""Routes for Procore inspection AI sync and highlighted-area Procore deep links."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, cast

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ai.agents.procore_inspection_agent import (
    parse_app_highlight_label,
    reconcile_markup_link,
    run_procore_inspection_agent_sync,
)
from config import settings
from database import SessionLocal
from models.drawing_markup import DrawingMarkup
from models.models import Company, Drawing, ProcoreConnection, Project
from models.procore_inspection_link import (
    InspectionProcoreLink,
    ProcoreAccountInspection,
)

router = APIRouter(tags=["procore-inspection-links"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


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
        raise HTTPException(404, f"drawing {drawing_id} not found")

    project = db.get(Project, cast(int, drawing.project_id)) if drawing.project_id else None
    company_id = cast(Optional[int], project.company_id) if project is not None else None

    # Lazily reconcile any active highlighted inspection markups on this drawing
    # that don't yet have a link row (against cached Procore account inspections).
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
            if m.id not in existing_markup_ids and parse_app_highlight_label(m.label) is not None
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
                    candidates=candidates,
                )

    links = (
        db.query(InspectionProcoreLink)
        .filter(InspectionProcoreLink.drawing_id == drawing_id)
        .order_by(InspectionProcoreLink.id.asc())
        .all()
    )
    return links


@router.post("/api/procore/inspection-sync")
async def trigger_procore_inspection_sync(
    company_id: Optional[int] = Query(default=None),
    project_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run the Procore inspection AI agent immediately for the connected Procore account."""
    conn = _resolve_active_connection(db, company_id=company_id, project_id=project_id)
    if conn is None:
        raise HTTPException(
            400,
            "No active Procore connection found. Connect your Procore account first.",
        )

    resolved_company_id = cast(int, conn.company_id)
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
    company_id: Optional[int] = Query(default=None),
    project_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return Procore inspection AI sync schedule and match summary."""
    conn = _resolve_active_connection(db, company_id=company_id, project_id=project_id)
    interval_hours = float(settings.procore_sync_interval_hours)
    if conn is None:
        return {
            "connected": False,
            "companyId": company_id,
            "intervalHours": interval_hours,
            "lastSyncedAt": None,
            "nextSyncAt": None,
            "cachedInspectionsCount": 0,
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
        "linksMatched": int(matched),
        "linksUnmatched": int(unmatched),
    }
