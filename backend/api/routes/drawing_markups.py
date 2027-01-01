"""Routes for contract-drawing markups. Mount with ``app.include_router(drawing_markups.router)``."""

from __future__ import annotations
from errors import DrawingNotFound, NotFound

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.security import require_company_membership
from config import settings
from database import get_db
from models.models import Drawing, Project
from services import drawing_markups as svc

router = APIRouter(tags=["drawing-markups"])


def current_user_name(
    request: Request,
    x_procore_user: str | None = Header(default=None),
) -> str:
    """Name stored on a markup. A signed-in user wins over the client header."""
    user = getattr(request.state, "user", None) or {}
    email = user.get("email") if isinstance(user, dict) else None
    if isinstance(email, str) and email.strip():
        return email.strip()
    if not settings.auth_required:
        header_name = (x_procore_user or "").strip()
        if header_name:
            return header_name
    return "unknown"


class MarkupIn(BaseModel):
    page: int = Field(default=1, ge=1)
    kind: str
    points: list[list[float]]
    label: str | None = None
    inspection_type: str | None = None
    status: str | None = None
    color: str | None = None
    inspection_run_id: int | None = None
    is_inspection_highlight: bool = False


class MarkupPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    points: list[list[float]] | None = None
    label: str | None = None
    inspection_type: str | None = None
    status: str | None = None
    color: str | None = None


class MarkupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: int
    drawingId: int = Field(validation_alias="drawing_id")
    page: int
    kind: str
    points: list[list[float]] = Field(validation_alias="points_json")
    label: str | None
    inspectionType: str | None = Field(validation_alias="inspection_type")
    status: str | None
    color: str | None
    createdBy: str = Field(validation_alias="created_by")
    createdAt: datetime = Field(validation_alias="created_at")
    updatedAt: datetime = Field(validation_alias="updated_at")
    inspectionRunId: int | None = Field(default=None, validation_alias="inspection_run_id")
    inspectionLayerId: int | None = Field(default=None, validation_alias="inspection_layer_id")
    isInspectionHighlight: bool = Field(default=False, validation_alias="is_inspection_highlight")


def _drawing_or_404(db: Session, drawing_id: int) -> Drawing:
    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        raise DrawingNotFound("drawing {drawing_id} not found".format(drawing_id=drawing_id), details={"drawing_id": drawing_id})
    return drawing


def _require_drawing_membership(request: Request, db: Session, drawing: Drawing) -> None:
    project = db.get(Project, int(drawing.project_id))
    if project is None:
        raise DrawingNotFound(
            "drawing {drawing_id} not found".format(drawing_id=drawing.id),
            details={"drawing_id": drawing.id},
        )
    require_company_membership(request, db, int(project.company_id))


def _markup_or_404(db: Session, markup_id: int):
    row = svc.get_markup(db, markup_id)
    if row is None:
        raise NotFound("markup not found")
    return row


def _authorize_markup(request: Request, db: Session, row) -> Drawing:
    drawing = _drawing_or_404(db, int(row.drawing_id))
    _require_drawing_membership(request, db, drawing)
    if (
        bool(row.is_inspection_highlight)
        and row.inspection_layer_id is None
        and row.inspection_run_id is not None
    ):
        svc.require_run_for_drawing(db, int(row.drawing_id), int(row.inspection_run_id))
    return drawing


@router.get("/api/drawings/{drawing_id}/markups", response_model=list[MarkupOut])
def list_markups(
    drawing_id: int,
    request: Request,
    page: int | None = Query(default=None, ge=1),
    inspection_type: str | None = None,
    status: str | None = None,
    inspection_run_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    drawing = _drawing_or_404(db, drawing_id)
    _require_drawing_membership(request, db, drawing)
    return svc.list_markups(
        db,
        drawing_id,
        page=page,
        inspection_type=inspection_type,
        status=status,
        inspection_run_id=inspection_run_id,
    )


class MarkupBatchIn(BaseModel):
    markups: list[MarkupIn] = Field(min_length=1, max_length=svc.MAX_BATCH)


class MarkupPiecesIn(BaseModel):
    pieces: list[list[list[float]]] = Field(max_length=svc.MAX_BATCH)


@router.post("/api/drawings/{drawing_id}/markups", response_model=MarkupOut, status_code=201)
def create_markup(
    drawing_id: int,
    body: MarkupIn,
    request: Request,
    db: Session = Depends(get_db),
    user: str = Depends(current_user_name),
):
    drawing = _drawing_or_404(db, drawing_id)
    _require_drawing_membership(request, db, drawing)
    return svc.create_markup(
        db, drawing_id=drawing_id, page=body.page, created_by=user, kind=body.kind, points=body.points,
        label=body.label, inspection_type=body.inspection_type, status=body.status, color=body.color,
        inspection_run_id=body.inspection_run_id, is_inspection_highlight=body.is_inspection_highlight,
    )


@router.post("/api/drawings/{drawing_id}/markups/batch", response_model=list[MarkupOut], status_code=201)
def create_markups_batch(
    drawing_id: int,
    body: MarkupBatchIn,
    request: Request,
    db: Session = Depends(get_db),
    user: str = Depends(current_user_name),
):
    drawing = _drawing_or_404(db, drawing_id)
    _require_drawing_membership(request, db, drawing)
    return svc.create_markups(
        db,
        drawing_id=drawing_id,
        created_by=user,
        items=[item.model_dump() for item in body.markups],
    )


@router.put("/api/markups/{markup_id}/pieces", response_model=list[MarkupOut])
def replace_markup_pieces(
    markup_id: int,
    body: MarkupPiecesIn,
    request: Request,
    inspection_run_id: int | None = Query(default=None),
    inspection_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    row = _markup_or_404(db, markup_id)
    _authorize_markup(request, db, row)
    svc.assert_markup_highlight_scope(
        row, inspection_type=inspection_type, inspection_run_id=inspection_run_id
    )
    return svc.replace_markup_with_pieces(db, row, body.pieces)


@router.patch("/api/markups/{markup_id}", response_model=MarkupOut)
def patch_markup(
    markup_id: int,
    body: MarkupPatch,
    request: Request,
    inspection_run_id: int | None = Query(default=None),
    inspection_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    row = _markup_or_404(db, markup_id)
    _authorize_markup(request, db, row)
    svc.assert_markup_highlight_scope(
        row, inspection_type=inspection_type, inspection_run_id=inspection_run_id
    )
    return svc.update_markup(db, row, body.model_dump(exclude_unset=True))


@router.delete("/api/markups/{markup_id}", status_code=204)
def remove_markup(
    markup_id: int,
    request: Request,
    inspection_run_id: int | None = Query(default=None),
    inspection_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    row = _markup_or_404(db, markup_id)
    _authorize_markup(request, db, row)
    svc.assert_markup_highlight_scope(
        row, inspection_type=inspection_type, inspection_run_id=inspection_run_id
    )
    svc.delete_markup(db, row)


@router.get("/api/drawings/{drawing_id}/markups/summary")
def markup_summary(
    drawing_id: int,
    request: Request,
    page: int | None = Query(default=None, ge=1),
    inspection_run_id: int | None = Query(default=None),
    inspection_type: str | None = None,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    drawing = _drawing_or_404(db, drawing_id)
    _require_drawing_membership(request, db, drawing)
    return svc.summary(
        db,
        drawing_id,
        page,
        inspection_run_id=inspection_run_id,
        inspection_type=inspection_type,
    )
