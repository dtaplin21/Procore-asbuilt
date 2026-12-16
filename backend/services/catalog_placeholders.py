"""Empty catalog responses for submittals, RFIs, inspections, and objects.

These methods never read the database. StorageService keeps the same
signatures so older routes still import one service.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def get_submittals(project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    del project_id
    return []


def get_submittal(submittal_id: str) -> Optional[Dict[str, Any]]:
    del submittal_id
    return None


def create_submittal(submittal_data: dict) -> Dict[str, Any]:
    return dict(submittal_data)


def update_submittal(submittal_id: str, updates: dict) -> Optional[Dict[str, Any]]:
    del submittal_id, updates
    return None


def get_rfis(project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    del project_id
    return []


def get_rfi(rfi_id: str) -> Optional[Dict[str, Any]]:
    del rfi_id
    return None


def create_rfi(rfi_data: dict) -> Dict[str, Any]:
    return dict(rfi_data)


def update_rfi(rfi_id: str, updates: dict) -> Optional[Dict[str, Any]]:
    del rfi_id, updates
    return None


def get_inspections(
    project_id: Optional[str] = None,
    *,
    limit: int = 50,
    offset: int = 0,
) -> tuple[List[Dict[str, Any]], int]:
    """Placeholder list. Always empty."""
    del project_id, limit, offset
    return [], 0


def get_inspection(inspection_id: str) -> Optional[Dict[str, Any]]:
    del inspection_id
    return None


def create_inspection(inspection_data: dict) -> Dict[str, Any]:
    return dict(inspection_data)


def update_inspection(inspection_id: str, updates: dict) -> Optional[Dict[str, Any]]:
    del inspection_id, updates
    return None


def get_objects(project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    del project_id
    return []


def get_object(object_id: str) -> Optional[Dict[str, Any]]:
    del object_id
    return None


def get_dashboard_stats() -> Dict[str, Any]:
    return {
        "total_projects": 0,
        "active_projects": 0,
        "total_submittals": 0,
        "pending_review": 0,
        "approved_today": 0,
        "open_rfis": 0,
        "overdue_rfis": 0,
        "scheduled_inspections": 0,
        "pass_rate": 100,
        "ai_insights_count": 0,
        "critical_alerts": 0,
    }
