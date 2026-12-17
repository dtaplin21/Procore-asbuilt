"""Findings created by inspections and listed as insights.

StorageService delegates here. Creating a finding still logs after the row
is committed. The idempotency key is accepted and ignored, matching the
previous method.
"""

from __future__ import annotations

from typing import List, Optional, cast

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.models import Finding, Project
from observability.workflow_logging import log_finding_created


def create_finding(
    db: Session,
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
    """Create a Finding. Model rows stay unconfirmed until a person accepts them."""
    del idempotency_key
    finding = Finding(
        project_id=project_id,
        type=type,
        severity=severity,
        title=title,
        description=description,
        affected_items=affected_items or [],
        drawing_id=drawing_id,
        source=source if source in ("human", "model", "procore") else "human",
    )
    db.add(finding)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(finding)
    log_finding_created(
        project_id=cast(int, finding.project_id),
        finding_id=cast(int, finding.id),
        evidence_ids=None,
        finding_type=cast(str, finding.type),
        severity=cast(str, finding.severity),
    )
    return finding


def get_insights(
    db: Session,
    project_id: Optional[int] = None,
    *,
    limit: int = 50,
    offset: int = 0,
    company_ids: Optional[List[int]] = None,
) -> tuple[List[Finding], int]:
    """List findings with pagination. Returns (items, total)."""
    query = db.query(Finding)
    if project_id is not None:
        query = query.filter(Finding.project_id == project_id)
    if company_ids is not None:
        if not company_ids:
            return [], 0
        query = query.join(Project, Finding.project_id == Project.id).filter(
            Project.company_id.in_(company_ids)
        )
    ordered = query.order_by(Finding.created_at.desc(), Finding.id.desc())
    total = ordered.count()
    items = ordered.limit(limit).offset(offset).all()
    return items, total


def get_project_findings(
    db: Session,
    project_id: int,
    limit: Optional[int] = None,
) -> List[Finding]:
    """List findings for a project. Use get_insights for a paginated page."""
    query = db.query(Finding).filter(Finding.project_id == project_id)
    query = query.order_by(Finding.created_at.desc(), Finding.id.desc())
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def list_findings_by_project(
    db: Session,
    project_id: int,
    limit: Optional[int] = None,
) -> List[Finding]:
    """Alias of get_project_findings."""
    return get_project_findings(db, project_id, limit=limit)


def count_project_findings(db: Session, project_id: int) -> int:
    """Count findings for a project."""
    return db.query(Finding).filter(Finding.project_id == project_id).count()


def get_finding(
    db: Session,
    finding_id: int,
    project_id: Optional[int] = None,
) -> Optional[Finding]:
    query = db.query(Finding).filter(Finding.id == finding_id)
    if project_id is not None:
        query = query.filter(Finding.project_id == project_id)
    return query.first()


def resolve_insight(db: Session, insight_id: int) -> Optional[Finding]:
    finding = db.query(Finding).filter(Finding.id == insight_id).first()
    if finding is None:
        return None

    setattr(finding, "resolved", True)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(finding)
    return finding
