"""Inspection runs, results, overlays, and the findings attached to a run."""

from datetime import datetime, timezone
from typing import cast

from sqlalchemy.orm import Session

from models.models import Finding, Project
from services.drawing_store import create_drawing
from services.inspection_run_store import (
    create_drawing_overlay,
    create_inspection_result,
    create_inspection_run,
    get_inspection_run_with_details,
    list_findings_for_inspection_run,
    list_inspection_runs,
    update_inspection_run_status,
)
from services.storage import StorageService


def test_run_status_result_overlay_and_finding(db_session: Session, project: Project) -> None:
    pid = cast(int, project.id)
    drawing = create_drawing(
        db_session,
        pid,
        source="upload",
        name="master.pdf",
        storage_key=f"drawings/{pid}/run-master.pdf",
        content_type="application/pdf",
    )
    master_id = cast(int, drawing.id)
    run = create_inspection_run(db_session, pid, master_id, inspection_type="plumbing")
    assert run.status == "queued"

    other = create_inspection_run(db_session, pid, master_id, inspection_type="electrical")
    queued, total = list_inspection_runs(db_session, pid, status="queued")
    assert total == 2
    assert {item.id for item in queued} == {run.id, other.id}

    finished_at = datetime.now(timezone.utc)
    updated = update_inspection_run_status(
        db_session,
        int(run.id),
        "complete",
        completed_at=finished_at,
        error_message="temporary",
    )
    assert updated is not None
    cleared = update_inspection_run_status(
        db_session,
        int(run.id),
        "complete",
        clear_error_message=True,
    )
    assert cleared is not None
    assert cleared.error_message is None
    assert update_inspection_run_status(db_session, 999999, "failed") is None

    result = create_inspection_result(db_session, int(run.id), "pass", notes="ok")
    assert result.outcome == "pass"

    finding = Finding(
        project_id=pid,
        type="deviation",
        severity="high",
        title="Slope",
        description="Too flat",
        drawing_id=master_id,
    )
    db_session.add(finding)
    db_session.commit()
    db_session.refresh(finding)

    overlay = create_drawing_overlay(
        db_session,
        master_id,
        {"type": "point"},
        "fail",
        {"finding_id": str(finding.id)},
        inspection_run_id=int(run.id),
        label="slope",
    )
    ignored = create_drawing_overlay(
        db_session,
        master_id,
        {"type": "point"},
        "unknown",
        {"finding_id": "not-a-number"},
        inspection_run_id=int(run.id),
    )
    found = list_findings_for_inspection_run(db_session, int(run.id))
    assert [row.id for row in found] == [finding.id]
    assert ignored.id != overlay.id

    details = get_inspection_run_with_details(db_session, pid, int(run.id))
    assert details is not None
    assert details["run"].id == run.id
    assert details["master_drawing"].id == master_id
    assert details["inspection_result"].id == result.id
    assert {item.id for item in details["overlays"]} == {overlay.id, ignored.id}
    assert details["findings"][0].id == finding.id
    assert get_inspection_run_with_details(db_session, pid, 999999) is None

    same = StorageService(db_session).get_inspection_run(pid, int(run.id))
    assert same is not None
    assert same.status == "complete"
