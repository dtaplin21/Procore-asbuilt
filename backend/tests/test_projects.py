import io
from typing import cast

from datetime import datetime, timezone

import fitz
from fastapi.testclient import TestClient

"""Basic API tests for project-related endpoints.

Importing ``app`` requires ensuring the ``backend`` package is on sys.path.  The
most reliable way in a pytest environment is to import via the package
namespace rather than relying on the current working directory.
"""

from models.models import Drawing, Project
from services.storage import StorageService, get_project_master_drawing


def _minimal_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=200, height=200)
    page.insert_text((50, 100), "P0")
    out = doc.tobytes()
    doc.close()
    return out


def test_create_project_starts_empty(client: TestClient, db_session) -> None:
    response = client.post("/api/projects", json={"name": "  Site A  "})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Site A"
    assert body["status"] == "active"
    project_id = body["id"]
    try:
        summary = client.get(f"/api/projects/{project_id}/dashboard/summary")
        assert summary.status_code == 200
        kpis = summary.json()["kpis"]
        assert kpis["drawings_count"] == 0
        assert kpis["evidence_count"] == 0
        assert kpis["inspections_count"] == 0
        fetched = client.get(f"/api/projects/{project_id}")
        assert fetched.status_code == 200
        assert fetched.json()["id"] == project_id
        assert fetched.json()["name"] == "Site A"
    finally:
        db_session.query(Project).filter(Project.id == project_id).delete()
        db_session.commit()


def test_job_user_is_created_when_database_has_none(db_session, project: Project) -> None:
    from models.models import User
    from services.storage import StorageService

    if db_session.query(User).count():
        return
    user_id = StorageService(db_session).job_user_id_for_project(cast(int, project.id))
    created = db_session.get(User, user_id)
    assert created is not None
    assert created.email == "local@localhost"
    db_session.rollback()


def test_create_project_rejects_blank_name(client: TestClient) -> None:
    response = client.post("/api/projects", json={"name": "   "})
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "Project name is required"
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def test_dashboard_summary_returns_404_when_missing(client: TestClient) -> None:
    # use a project id that is extremely unlikely to exist
    response = client.get("/api/projects/999999/dashboard/summary")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "PROJECT_NOT_FOUND"
    assert body["error"]["message"] == "Project not found"
    assert body["error"]["request_id"]


def test_dashboard_summary_includes_master_drawing_id(
    client: TestClient, db_session, project: Project
) -> None:
    """GET /dashboard/summary exposes canonical master as project.masterDrawingId and masterDrawing."""
    storage = StorageService(db_session)
    pid = cast(int, project.id)
    master = storage.create_drawing(
        pid,
        source="upload",
        name="master.pdf",
        storage_key=f"drawings/test/{pid}/master.pdf",
        content_type="application/pdf",
    )
    response = client.get(f"/api/projects/{pid}/dashboard/summary")
    assert response.status_code == 200
    data = response.json()
    assert data["project"]["masterDrawingId"] == master.id
    assert data["masterDrawing"] is not None
    assert data["masterDrawing"]["id"] == master.id
    assert data["masterDrawing"]["name"] == "master.pdf"


def test_create_drawing_sets_project_master_drawing_id(
    db_session, project: Project
) -> None:
    storage = StorageService(db_session)
    pid = cast(int, project.id)
    drawing = storage.create_drawing(
        pid,
        source="upload",
        name="sheet.pdf",
        storage_key=f"drawings/test/{pid}/sheet.pdf",
        content_type="application/pdf",
    )
    db_session.refresh(project)
    assert cast(int | None, project.master_drawing_id) == cast(int, drawing.id)


def test_projects_router_upload_sets_canonical_master(
    client: TestClient, db_session, project: Project
) -> None:
    """POST /api/projects/{id}/drawings sets projects.master_drawing_id."""
    pid = cast(int, project.id)
    pdf = _minimal_pdf_bytes()
    files = {"file": ("sub_sheet.pdf", io.BytesIO(pdf), "application/pdf")}
    data = {"upload_intent": "sub"}
    response = client.post(
        f"/api/projects/{pid}/drawings",
        files=files,
        data=data,
        headers={"Idempotency-Key": "project-master-upload"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    db_session.refresh(project)
    assert cast(int | None, project.master_drawing_id) == body["id"]


def test_get_project_master_drawing_prefers_project_master_drawing_id(
    db_session, project: Project
) -> None:
    """Canonical master is ``projects.master_drawing_id`` when set."""
    storage = StorageService(db_session)
    pid = cast(int, project.id)
    master = storage.create_drawing(
        pid,
        source="upload",
        name="master.pdf",
        storage_key=f"drawings/test/{pid}/m1.pdf",
        content_type="application/pdf",
    )
    db_session.refresh(project)
    assert cast(int | None, project.master_drawing_id) == cast(int, master.id)

    got = storage.get_project_master_drawing(pid)
    assert got is not None and cast(int, got.id) == cast(int, master.id)

    got_fn = get_project_master_drawing(db_session, pid)
    assert got_fn is not None and cast(int, got_fn.id) == cast(int, master.id)


def test_get_project_master_drawing_returns_none_without_canonical_fk(
    db_session, project: Project
) -> None:
    """When ``master_drawing_id`` is unset, there is no canonical master."""
    pid = cast(int, project.id)
    older = Drawing(
        project_id=pid,
        source="upload",
        name="old-sheet.pdf",
        storage_key=f"drawings/test/{pid}/old.pdf",
        content_type="application/pdf",
        processing_status="pending",
        updated_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    db_session.add(older)
    db_session.commit()
    db_session.refresh(project)
    assert project.master_drawing_id is None

    storage = StorageService(db_session)
    assert storage.get_project_master_drawing(pid) is None
