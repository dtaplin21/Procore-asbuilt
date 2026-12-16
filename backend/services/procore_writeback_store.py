"""Procore writeback rows.

StorageService delegates here. Create and update commit the session the
same way the previous methods did, including when the database raises.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from models.models import ProcoreWriteback


def create_procore_writeback(
    db: Session,
    *,
    project_id: int,
    writeback_type: str,
    mode: str,
    idempotency_key: str,
    inspection_run_id: Optional[int] = None,
    finding_id: Optional[int] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> ProcoreWriteback:
    row = ProcoreWriteback(
        project_id=project_id,
        inspection_run_id=inspection_run_id,
        finding_id=finding_id,
        writeback_type=writeback_type,
        mode=mode,
        status="in_progress",
        payload=payload,
        idempotency_key=idempotency_key,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_procore_writeback(
    db: Session,
    writeback_id: int,
    *,
    status: str,
    procore_response: Optional[Dict[str, Any]] = None,
    resource_reference: Optional[Dict[str, Any]] = None,
) -> Optional[ProcoreWriteback]:
    row = db.query(ProcoreWriteback).filter(ProcoreWriteback.id == writeback_id).first()
    if row is None:
        return None
    row.status = status  # type: ignore[assignment]
    if procore_response is not None:
        row.procore_response = procore_response  # type: ignore[assignment]
    if resource_reference is not None:
        row.resource_reference = resource_reference  # type: ignore[assignment]
    db.commit()
    db.refresh(row)
    return row
