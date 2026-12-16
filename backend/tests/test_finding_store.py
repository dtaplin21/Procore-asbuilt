"""Findings: create, list, count, resolve, and the project dashboard counts."""

from typing import cast

from sqlalchemy.orm import Session

from models.models import Project, User
from services.finding_store import (
    count_project_findings,
    create_finding,
    get_finding,
    get_insights,
    get_project_findings,
    list_findings_by_project,
    resolve_insight,
)
from services.storage import StorageService


def test_findings_list_resolve_and_dashboard(db_session: Session, project: Project) -> None:
    pid = cast(int, project.id)
    first = create_finding(
        db_session,
        pid,
        title="First",
        description="Older",
        severity="low",
        affected_items=["valve"],
        idempotency_key="ignored",
    )
    second = create_finding(
        db_session,
        pid,
        type="warning",
        severity="high",
        title="Second",
        description="Newer",
    )
    assert first.resolved is False
    assert first.affected_items == ["valve"]

    page, total = get_insights(db_session, pid, limit=1, offset=0)
    assert total == 2
    assert [row.id for row in page] == [second.id]
    assert count_project_findings(db_session, pid) == 2
    assert [row.id for row in get_project_findings(db_session, pid, limit=1)] == [second.id]
    assert [row.id for row in list_findings_by_project(db_session, pid)] == [second.id, first.id]

    assert get_finding(db_session, int(first.id), project_id=pid) is not None
    assert get_finding(db_session, int(first.id), project_id=pid + 1) is None
    assert resolve_insight(db_session, 999999) is None

    resolved = resolve_insight(db_session, int(first.id))
    assert resolved is not None
    assert resolved.resolved is True

    summary = StorageService(db_session).get_project_dashboard_summary(pid)
    assert summary["kpis"]["total_findings"] == 2
    assert summary["kpis"]["open_findings"] == 1
    assert summary["project"]["id"] == pid
    assert summary["sync_health"]["connected"] is False
    assert summary["sync_health"]["error_message"] is None
    assert StorageService(db_session).get_project_dashboard_summary(999999) == {}

    same = StorageService(db_session).get_finding(int(second.id), pid)
    assert same is not None
    assert same.title == "Second"


def test_usage_log_writeback_and_empty_catalog(
    db_session: Session, project: Project, company
) -> None:
    user = User(email=f"usage-{project.id}@example.com")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    storage = StorageService(db_session)
    log = storage.create_usage_log(
        int(user.id),
        "drawing_processed",
        company_id=int(company.id),
        resource_type="drawing",
        processing_time=1.5,
        metadata={"pages": 2},
    )
    assert log.action == "drawing_processed"
    assert log.log_metadata == {"pages": 2}

    row = storage.create_procore_writeback(
        project_id=int(project.id),
        writeback_type="observation",
        mode="create",
        idempotency_key=f"wb-{project.id}",
        payload={"title": "Slope"},
    )
    assert row.status == "in_progress"
    updated = storage.update_procore_writeback(
        int(row.id),
        status="complete",
        procore_response={"id": 9},
        resource_reference={"type": "observation"},
    )
    assert updated is not None
    assert updated.status == "complete"
    assert updated.procore_response == {"id": 9}
    assert storage.update_procore_writeback(999999, status="failed") is None

    payload = {"title": "copied"}
    created = storage.create_submittal(payload)
    assert created == payload
    assert created is not payload
    assert storage.get_submittals("1") == []
    assert storage.get_submittal("missing") is None
    assert storage.update_submittal("1", {}) is None
    assert storage.get_rfis() == []
    assert storage.create_rfi({"n": 1}) == {"n": 1}
    assert storage.get_inspections(limit=1, offset=0) == ([], 0)
    assert storage.get_objects() == []
    assert storage.get_object("x") is None
    stats = storage.get_dashboard_stats()
    assert stats["pass_rate"] == 100
    assert stats["total_projects"] == 0
