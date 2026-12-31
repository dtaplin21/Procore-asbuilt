"""
Dashboard and cross-project metrics.

Inspection coverage KPIs live here so StorageService and routes stay thin.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from models.models import Drawing


def get_current_drawing_for_project(
    db: Session,
    project_id: int,
    current_drawing_id: int | None = None,
) -> Drawing | None:
    """
    Optional workspace-selected master drawing for dashboard summary.

    When ``current_drawing_id`` is set, returns that row if it belongs to ``project_id``;
    otherwise returns ``None`` (caller should not infer a default master).
    """
    if current_drawing_id is None:
        return None
    return (
        db.query(Drawing)
        .filter(Drawing.id == current_drawing_id, Drawing.project_id == project_id)
        .first()
    )


def get_project_inspection_coverage(db: Session, project_id: int) -> dict:
    """
    Master inspection coverage for dashboard KPIs.

    * ``total_masters_count`` — ``1`` when ``projects.master_drawing_id`` is set, else ``0``.
    * ``inspected_count`` — distinct masters with at least one **complete** inspection run.
    """
    from services.storage import StorageService

    storage = StorageService(db)
    total_masters_count = storage.count_project_master_drawings(project_id)
    inspected_count = storage.count_drawings_with_inspection_run(project_id)

    if total_masters_count > 0:
        label = (
            f"{inspected_count} of {total_masters_count} master drawing(s) have been "
            f"inspected for this project."
        )
    else:
        label = "Upload a master drawing to start inspection coverage tracking."

    return {
        "inspected_count": inspected_count,
        "total_masters_count": total_masters_count,
        "label": label,
    }


def get_project_dashboard_summary(
    db: Session,
    project_id: int,
    procore_user_id: str | None = None,
    current_drawing_id: int | None = None,
) -> dict:
    """Project dashboard payload. An unknown project returns an empty dict."""
    from typing import cast

    from models.models import EvidenceRecord, Finding, InspectionRun
    from services.drawing_store import get_drawing
    from services.procore_connection_store import get_active_connection
    from services.project_store import get_project

    project = get_project(db, project_id)
    if project is None:
        return {}

    conn = None
    if procore_user_id:
        conn = get_active_connection(db, procore_user_id)

    connected = conn is not None
    active_company_id = conn.company_id if conn is not None else None
    project_company_id = cast(int, project.company_id)
    matches_active_company = (
        bool(active_company_id == project_company_id) if active_company_id is not None else False
    )

    current_drawing_row = get_current_drawing_for_project(db, project_id, current_drawing_id)
    canonical_master_id = getattr(project, "master_drawing_id", None)
    canonical_master_id_int = (
        cast(int, canonical_master_id) if canonical_master_id is not None else None
    )
    master_drawing_summary: dict | None = None
    if canonical_master_id_int is not None:
        md_row = get_drawing(db, project_id, canonical_master_id_int)
        if md_row is not None:
            master_drawing_summary = {
                "id": cast(int, md_row.id),
                "name": md_row.name,
                "updated_at": md_row.updated_at,
            }

    total_findings = db.query(Finding).filter(Finding.project_id == project_id).count()
    open_findings = db.query(Finding).filter(
        Finding.project_id == project_id,
        Finding.resolved.is_(False),
    ).count()
    from services.drawing_store import MASTER_SHEET_SOURCES

    drawings_count = (
        db.query(Drawing)
        .filter(
            Drawing.project_id == project_id,
            Drawing.source.in_(MASTER_SHEET_SOURCES),
        )
        .count()
    )
    evidence_count = db.query(EvidenceRecord).filter(EvidenceRecord.project_id == project_id).count()
    inspections_count = db.query(InspectionRun).filter(InspectionRun.project_id == project_id).count()

    inspection_coverage = get_project_inspection_coverage(db, project_id)
    high_severity = get_unresolved_high_severity_diff_metric(db)

    # Return datetimes as datetime objects. A Pydantic response model serializes them.
    return {
        "project": {
            "id": cast(int, project.id),
            "name": project.name,
            "company_id": project_company_id,
            "procore_project_id": getattr(project, "procore_project_id", None),
            "master_drawing_id": canonical_master_id_int,
        },
        "company_context": {
            "active_company_id": active_company_id,
            "project_company_id": project_company_id,
            "matches_active_company": matches_active_company,
        },
        "sync_health": {
            "connected": connected,
            "sync_status": getattr(project, "sync_status", None) or "idle",
            "project_last_sync_at": getattr(project, "last_sync_at", None),
            "token_expires_at": getattr(conn, "token_expires_at", None) if conn is not None else None,
            "error_message": None if connected else ("Not connected to Procore" if procore_user_id else None),
        },
        "current_drawing": (
            {
                "id": cast(int, current_drawing_row.id),
                "name": current_drawing_row.name,
                "updated_at": current_drawing_row.updated_at,
            }
            if current_drawing_row
            else None
        ),
        "master_drawing": master_drawing_summary,
        "kpis": {
            "total_findings": total_findings,
            "open_findings": open_findings,
            "drawings_count": drawings_count,
            "evidence_count": evidence_count,
            "inspections_count": inspections_count,
            "inspection_coverage": inspection_coverage,
            "high_severity_diff_risk": high_severity,
        },
    }


def get_unresolved_high_severity_diff_metric(db: Session) -> dict:
    """Deprecated compare KPI — compare stack removed; always returns zero."""
    _ = db
    return {
        "unresolved_high_severity_count": 0,
        "label": "Compare diffs removed; no unresolved diff risk metric.",
    }


__all__ = [
    "get_current_drawing_for_project",
    "get_project_dashboard_summary",
    "get_project_inspection_coverage",
    "get_unresolved_high_severity_diff_metric",
]
