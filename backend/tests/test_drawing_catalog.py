"""Paged drawing catalog: upload order, with the newest sheets pinned first."""

from datetime import datetime, timedelta
from typing import cast

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from models.models import Project
from services.drawing_store import create_auxiliary_drawing, create_drawing, search_drawings


def _sheet(db: Session, project_id: int, name: str, uploaded_at: datetime):
    row = create_drawing(
        db,
        project_id,
        source="upload",
        name=name,
        storage_key=f"drawings/{project_id}/{name}.pdf",
        content_type="application/pdf",
    )
    row.created_at = uploaded_at  # type: ignore[assignment]
    db.commit()
    db.refresh(row)
    return row


def test_catalog_pins_recent_uploads_then_follows_the_chosen_order(
    db_session: Session, project: Project
) -> None:
    pid = cast(int, project.id)
    other = Project(
        company_id=project.company_id,
        name="Other",
        procore_project_id=f"other-{pid}",
    )
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)

    uploaded = datetime(2026, 1, 1)
    for index, name in enumerate(["A-level", "B-level", "C-level", "D-level", "E-level"]):
        _sheet(db_session, pid, name, uploaded + timedelta(days=index))
    _sheet(db_session, cast(int, other.id), "A-level", uploaded)

    newest_first, total, recent_count = search_drawings(
        db_session, pid, order="uploaded_desc", limit=5
    )
    assert total == 5
    assert recent_count == 3
    assert [row.name for row in newest_first] == [
        "E-level",
        "D-level",
        "C-level",
        "B-level",
        "A-level",
    ]

    oldest_first, _, oldest_recent = search_drawings(
        db_session, pid, order="uploaded_asc", limit=5
    )
    assert oldest_recent == 3
    assert [row.name for row in oldest_first] == [
        "E-level",
        "D-level",
        "C-level",
        "A-level",
        "B-level",
    ]

    matched, matched_total, matched_recent = search_drawings(
        db_session, pid, query="e-le", order="uploaded_asc"
    )
    assert matched_total == 1
    assert matched_recent == 1
    assert matched[0].name == "E-level"

    wildcard, wildcard_total, _ = search_drawings(db_session, pid, query="%")
    assert wildcard_total == 0
    assert wildcard == []


def test_catalog_omits_inspection_and_linked_evidence_drawings(
    db_session: Session, project: Project
) -> None:
    pid = cast(int, project.id)
    uploaded = datetime(2026, 2, 1)
    _sheet(db_session, pid, "Master-sheet", uploaded)
    create_auxiliary_drawing(
        db_session,
        pid,
        source="inspection_evidence",
        name="Punch inspection.pdf",
        storage_key=f"evidence/{pid}/punch.pdf",
        content_type="application/pdf",
        original_filename="punch.pdf",
    )
    create_auxiliary_drawing(
        db_session,
        pid,
        source="linked_evidence",
        name="C4.20 install.pdf",
        storage_key=f"drawings/{pid}/c420.pdf",
        content_type="application/pdf",
        original_filename="c420.pdf",
    )

    rows, total, recent_count = search_drawings(db_session, pid, order="uploaded_desc")
    assert total == 1
    assert recent_count == 1
    assert [row.name for row in rows] == ["Master-sheet"]


def test_drawing_list_catalog_and_dashboard_omit_inspection_documents(
    client: TestClient, db_session: Session, project: Project
) -> None:
    pid = cast(int, project.id)
    _sheet(db_session, pid, "Master-sheet", datetime(2026, 2, 1))
    create_auxiliary_drawing(
        db_session,
        pid,
        source="inspection_evidence",
        name="Punch inspection.pdf",
        storage_key=f"evidence/{pid}/punch.pdf",
        content_type="application/pdf",
        original_filename="punch.pdf",
    )

    listed = client.get(f"/api/projects/{pid}/drawings")
    assert listed.status_code == 200
    assert [row["name"] for row in listed.json()["drawings"]] == ["Master-sheet"]

    catalog = client.get(f"/api/projects/{pid}/drawings/catalog")
    assert catalog.status_code == 200
    assert catalog.json()["total"] == 1
    assert [row["name"] for row in catalog.json()["drawings"]] == ["Master-sheet"]

    summary = client.get(f"/api/projects/{pid}/dashboard/summary")
    assert summary.status_code == 200
    assert summary.json()["kpis"]["drawings_count"] == 1
