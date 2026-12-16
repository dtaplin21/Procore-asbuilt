"""Usage log rows written after work such as a diff run.

StorageService delegates here.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.models import UsageLog


def create_usage_log(
    db: Session,
    user_id: int,
    action: str,
    *,
    company_id: Optional[int] = None,
    resource_type: Optional[str] = None,
    processing_time: Optional[float] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> UsageLog:
    """Create a UsageLog entry for telemetry. Optionally called after diff runs."""
    log = UsageLog(
        user_id=user_id,
        company_id=company_id,
        action=action,
        resource_type=resource_type,
        processing_time=processing_time,
        log_metadata=metadata,
    )
    db.add(log)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    db.refresh(log)
    return log
