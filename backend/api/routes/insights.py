from errors import Forbidden, NotFound
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session
from typing import Optional

from api.dependencies import get_db
from api.security import company_ids_for_user, user_can_access_company
from config import settings
from models.schemas import AIInsightResponse, InsightListResponse
from services.findings import workspace_link_metadata_for_finding
from services.storage import StorageService

router = APIRouter(prefix="/api/insights", tags=["insights"])


def _finding_to_insight(finding, db: Session) -> AIInsightResponse:
    """Convert Finding ORM to AIInsightResponse (id/str, camelCase, workspaceLink from run/overlay)."""
    base = AIInsightResponse.model_validate(finding)
    link = workspace_link_metadata_for_finding(finding, db)
    if link == base.workspace_link:
        return base
    return base.model_copy(update={"workspace_link": link})


@router.get("", response_model=InsightListResponse)
async def get_insights(
    request: Request,
    project_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """List AI findings/insights with pagination. Includes workspaceLink when tied to a drawing context."""
    company_ids = None
    if settings.auth_required and project_id is None:
        user = getattr(request.state, "user", None) or {}
        uid = user.get("id") if isinstance(user, dict) else None
        company_ids = company_ids_for_user(db, int(uid)) if isinstance(uid, int) else []
    storage = StorageService(db)
    items, total = storage.get_insights(
        project_id, limit=limit, offset=offset, company_ids=company_ids
    )
    insight_items = [_finding_to_insight(f, db) for f in items]
    return InsightListResponse(items=insight_items, total=total, limit=limit, offset=offset)


@router.patch("/{insight_id}/resolve", response_model=AIInsightResponse)
async def resolve_insight(insight_id: int, request: Request, db: Session = Depends(get_db)):
    storage = StorageService(db)
    existing = storage.get_finding(insight_id)
    if settings.auth_required:
        user = getattr(request.state, "user", None) or {}
        uid = user.get("id") if isinstance(user, dict) else None
        project = storage.get_project(int(existing.project_id)) if existing is not None else None
        company_id = int(project.company_id) if project is not None else None
        if (
            existing is None
            or company_id is None
            or not isinstance(uid, int)
            or not user_can_access_company(db, uid, company_id)
        ):
            if existing is not None:
                raise Forbidden("You don't have access to this.")
    insight = storage.resolve_insight(insight_id)
    if not insight:
        raise NotFound("Insight not found")
    return _finding_to_insight(insight, db)

