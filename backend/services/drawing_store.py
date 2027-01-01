"""Drawing rows and rendered pages.

StorageService delegates here. Callers keep the same methods. A failed
create rolls back the new row and does not change the project master.
"""

from __future__ import annotations

from typing import List, Optional, cast

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.models import Drawing, DrawingRendition


def _errors():
    import errors

    return errors


def get_drawing(db: Session, project_id: int, drawing_id: int) -> Optional[Drawing]:
    return (
        db.query(Drawing)
        .filter(Drawing.project_id == project_id, Drawing.id == drawing_id)
        .first()
    )


def drawing_exists_in_project(db: Session, project_id: int, drawing_id: int) -> bool:
    row = (
        db.query(Drawing.id)
        .filter(Drawing.project_id == project_id, Drawing.id == drawing_id)
        .first()
    )
    return row is not None


def get_drawing_by_id(db: Session, drawing_id: int) -> Optional[Drawing]:
    return db.query(Drawing).filter(Drawing.id == drawing_id).first()


# Sheets a person uploads or syncs as project drawings. Inspection PDFs and
# linked install sheets are stored as drawing rows for indexing, but they are
# not master-sheet candidates.
MASTER_SHEET_SOURCES = ("upload", "procore")


def is_master_sheet_source(source: Optional[str]) -> bool:
    return (source or "").strip().lower() in MASTER_SHEET_SOURCES


def list_drawings(db: Session, project_id: int) -> List[Drawing]:
    return (
        db.query(Drawing)
        .filter(Drawing.project_id == project_id)
        .order_by(Drawing.created_at.desc(), Drawing.id.desc())
        .all()
    )


def list_master_drawings(db: Session, project_id: int) -> List[Drawing]:
    return (
        db.query(Drawing)
        .filter(
            Drawing.project_id == project_id,
            Drawing.source.in_(MASTER_SHEET_SOURCES),
        )
        .order_by(Drawing.created_at.desc(), Drawing.id.desc())
        .all()
    )


def _like_fragment(raw: str) -> str:
    """Escape LIKE wildcards so a search is a literal name fragment."""
    return (
        raw.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


RECENT_DRAWING_COUNT = 3


def search_drawings(
    db: Session,
    project_id: int,
    *,
    query: Optional[str] = None,
    limit: int = 40,
    offset: int = 0,
    order: str = "uploaded_desc",
) -> tuple[List[Drawing], int, int]:
    """Page drawings in one project by upload date.

    The first page starts with the three most recently uploaded matches, then
    the rest in ``order``. ``uploaded_asc`` is first uploaded to last.
    ``uploaded_desc`` is last uploaded to first. A name fragment in ``query``
    limits both the recent pins and the rest of the page.
    """
    rows = db.query(Drawing).filter(
        Drawing.project_id == project_id,
        Drawing.source.in_(MASTER_SHEET_SOURCES),
    )
    text = (query or "").strip()
    if text:
        rows = rows.filter(Drawing.name.ilike(f"%{_like_fragment(text)}%", escape="\\"))
    total = rows.count()
    recent = (
        rows.order_by(Drawing.created_at.desc(), Drawing.id.desc())
        .limit(RECENT_DRAWING_COUNT)
        .all()
    )
    recent_ids = [cast(int, row.id) for row in recent]
    ordered = rows.filter(~Drawing.id.in_(recent_ids)) if recent_ids else rows
    if order == "uploaded_asc":
        ordered = ordered.order_by(Drawing.created_at.asc(), Drawing.id.asc())
    else:
        ordered = ordered.order_by(Drawing.created_at.desc(), Drawing.id.desc())

    if offset < len(recent):
        head = recent[offset:offset + limit]
        room = limit - len(head)
        tail = ordered.limit(room).all() if room else []
        return head + tail, total, len(head)

    tail = ordered.offset(offset - len(recent)).limit(limit).all()
    return tail, total, 0


def set_project_master(db: Session, project_id: int, drawing_id: int) -> None:
    """Declare the canonical master sheet. Does not commit."""
    from services.project_store import get_project

    project = get_project(db, project_id)
    if project is None:
        raise _errors().ProjectNotFound(
            f"Project {project_id} not found",
            details={"project_id": project_id},
        )
    drawing = get_drawing_by_id(db, drawing_id)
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


def project_has_no_canonical_master(db: Session, project_id: int) -> bool:
    from services.project_store import get_project

    project = get_project(db, project_id)
    return project is not None and getattr(project, "master_drawing_id", None) is None


def create_drawing(
    db: Session,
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
    db.add(drawing)
    try:
        db.flush()
        set_project_master(db, project_id, cast(int, drawing.id))
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(drawing)
    return drawing


def create_auxiliary_drawing(
    db: Session,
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
    db.add(drawing)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(drawing)
    return drawing


def set_drawing_processing_status(
    db: Session,
    drawing_id: int,
    status: str,
    error: Optional[str] = None,
    page_count: Optional[int] = None,
) -> Drawing:
    drawing = get_drawing_by_id(db, drawing_id)
    if not drawing:
        raise _errors().DrawingNotFound(
            f"Drawing {drawing_id} not found",
            details={"drawing_id": drawing_id},
        )
    setattr(drawing, "processing_status", status)
    setattr(drawing, "processing_error", error)
    if page_count is not None:
        setattr(drawing, "page_count", page_count)
    db.add(drawing)
    db.commit()
    db.refresh(drawing)
    return drawing


def upsert_drawing_rendition(
    db: Session,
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
        db.query(DrawingRendition)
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
    db.add(rendition)
    db.commit()
    db.refresh(rendition)
    return rendition


def get_drawing_rendition(
    db: Session, drawing_id: int, page_number: int
) -> Optional[DrawingRendition]:
    return (
        db.query(DrawingRendition)
        .filter(
            DrawingRendition.drawing_id == drawing_id,
            DrawingRendition.page_number == page_number,
            DrawingRendition.render_status == "ready",
        )
        .first()
    )


def list_drawing_renditions(db: Session, drawing_id: int) -> List[DrawingRendition]:
    return (
        db.query(DrawingRendition)
        .filter(DrawingRendition.drawing_id == drawing_id)
        .order_by(DrawingRendition.page_number.asc())
        .all()
    )
