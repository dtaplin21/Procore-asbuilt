"""Evidence records and their links to drawings.

StorageService delegates here. An RFI with the same source id is updated,
not inserted again.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.models import EvidenceDrawingLink, EvidenceRecord
from services.evidence_linking import replace_evidence_drawing_links


def create_evidence_record(
    db: Session,
    project_id: int,
    *,
    type: str,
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
    db.add(record)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(record)
    return record


def list_evidence_records(
    db: Session,
    project_id: int,
    *,
    type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[List[EvidenceRecord], int]:
    query = db.query(EvidenceRecord).filter(EvidenceRecord.project_id == project_id)
    if type is not None:
        query = query.filter(EvidenceRecord.type == type)
    ordered = query.order_by(EvidenceRecord.created_at.desc(), EvidenceRecord.id.desc())
    total = ordered.count()
    items = ordered.limit(limit).offset(offset).all()
    return items, total


def get_evidence_record(db: Session, project_id: int, evidence_id: int) -> Optional[EvidenceRecord]:
    return (
        db.query(EvidenceRecord)
        .filter(EvidenceRecord.project_id == project_id, EvidenceRecord.id == evidence_id)
        .first()
    )


def create_evidence_record_from_data(db: Session, project_id: int, data: dict) -> EvidenceRecord:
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
    db.add(record)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(record)
    return record


def update_evidence_record(
    db: Session,
    project_id: int,
    evidence_id: int,
    updates: dict,
) -> Optional[EvidenceRecord]:
    record = get_evidence_record(db, project_id, evidence_id)
    if record is None:
        return None
    for key, value in updates.items():
        if hasattr(record, key):
            setattr(record, key, value)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(record)
    return record


def relink_evidence_to_drawings(
    db: Session, project_id: int, evidence_id: int
) -> List[EvidenceDrawingLink]:
    record = get_evidence_record(db, project_id, evidence_id)
    if record is None:
        return []
    return replace_evidence_drawing_links(db, record)


def list_evidence_drawing_links(
    db: Session, project_id: int, evidence_id: int
) -> List[EvidenceDrawingLink]:
    return (
        db.query(EvidenceDrawingLink)
        .filter(
            EvidenceDrawingLink.project_id == project_id,
            EvidenceDrawingLink.evidence_id == evidence_id,
        )
        .order_by(EvidenceDrawingLink.id.asc())
        .all()
    )


def create_manual_evidence_drawing_link(
    db: Session,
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
    db.add(link)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(link)
    return link


def delete_evidence_record(db: Session, project_id: int, evidence_id: int) -> bool:
    record = get_evidence_record(db, project_id, evidence_id)
    if record is None:
        return False
    try:
        db.delete(record)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return True


def upsert_rfi_evidence_record(
    db: Session,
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
        db.query(EvidenceRecord)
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
        db.add(record)
    setattr(record, "title", title)
    setattr(record, "status", status)
    setattr(record, "text_content", text_content)
    setattr(record, "dates", dates or {})
    setattr(record, "attachments_json", attachments_json or [])
    setattr(record, "cross_refs_json", cross_refs_json or [])
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(record)
    return record
