"""Inspection-scoped highlight authorization, run lookup, and overlay binding."""

from __future__ import annotations

import uuid
from typing import cast

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.security import COOKIE_NAME, dump_session
from config import cors_allowed_origins, settings
from main import app
from models.drawing_markup import DrawingMarkup
from models.models import Company, Drawing, Project, User, UserCompany
from services.passwords import hash_password
from services.storage import StorageService

ORIGIN = {"Origin": cors_allowed_origins()[0]}
HIGHLIGHT = {
    "kind": "polyline",
    "points": [[0.2, 0.2], [0.4, 0.4]],
    "label": "Inspected",
    "status": "Passed",
    "inspection_type": "Civil",
    "is_inspection_highlight": True,
}


def _member(db: Session, company_id: int, role: str = "member") -> User:
    user = User(
        email=f"member-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("correct-horse"),
        session_version=1,
    )
    db.add(user)
    db.flush()
    db.add(UserCompany(user_id=int(user.id), company_id=company_id, role=role))
    db.commit()
    db.refresh(user)
    return user


def _auth_client(user: User) -> TestClient:
    client = TestClient(app)
    client.cookies.set(COOKIE_NAME, dump_session({"uid": int(user.id)}))
    return client


def test_get_inspection_run_is_scoped_to_the_project(
    client: TestClient, db_session: Session, project: Project, sample_pdf_drawing: Drawing
) -> None:
    storage = StorageService(db_session)
    run = storage.create_inspection_run(
        project_id=cast(int, project.id),
        master_drawing_id=cast(int, sample_pdf_drawing.id),
    )
    found = client.get(f"/api/projects/{project.id}/inspections/runs/{run.id}")
    assert found.status_code == 200
    assert found.json()["id"] == run.id
    assert found.json()["master_drawing_id"] == sample_pdf_drawing.id

    other = Project(
        company_id=project.company_id,
        name="Other",
        procore_project_id=f"pp-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(other)
    db_session.commit()
    missing = client.get(f"/api/projects/{other.id}/inspections/runs/{run.id}")
    assert missing.status_code == 404


def test_overlay_list_rejects_run_bound_to_another_drawing(
    client: TestClient, db_session: Session, project: Project, sample_pdf_drawing: Drawing
) -> None:
    other_drawing = Drawing(
        project_id=project.id,
        source="upload",
        name="Other.pdf",
        processing_status="ready",
    )
    db_session.add(other_drawing)
    db_session.commit()
    db_session.refresh(other_drawing)
    storage = StorageService(db_session)
    run = storage.create_inspection_run(
        project_id=cast(int, project.id),
        master_drawing_id=cast(int, other_drawing.id),
    )
    response = client.get(
        f"/api/projects/{project.id}/drawings/{sample_pdf_drawing.id}/overlays",
        params={"inspection_run_id": run.id},
    )
    assert response.status_code == 404


def test_authorization_blocks_other_company_cross_drawing_and_cross_run(
    db_session: Session, project: Project, sample_pdf_drawing: Drawing
) -> None:
    storage = StorageService(db_session)
    run = storage.create_inspection_run(
        project_id=cast(int, project.id),
        master_drawing_id=cast(int, sample_pdf_drawing.id),
    )
    other_drawing = Drawing(
        project_id=project.id,
        source="upload",
        name="Second.pdf",
        processing_status="ready",
    )
    db_session.add(other_drawing)
    db_session.commit()
    db_session.refresh(other_drawing)
    other_run = storage.create_inspection_run(
        project_id=cast(int, project.id),
        master_drawing_id=cast(int, other_drawing.id),
    )

    other_company = Company(name="Other Co", procore_company_id=f"pc-{uuid.uuid4().hex[:8]}")
    db_session.add(other_company)
    db_session.flush()
    other_project = Project(
        company_id=other_company.id,
        name="Foreign",
        procore_project_id=f"pp-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(other_project)
    db_session.commit()
    db_session.refresh(other_project)
    foreign_drawing = Drawing(
        project_id=other_project.id,
        source="upload",
        name="Foreign.pdf",
        processing_status="ready",
    )
    db_session.add(foreign_drawing)
    db_session.commit()
    db_session.refresh(foreign_drawing)
    foreign_run = storage.create_inspection_run(
        project_id=cast(int, other_project.id),
        master_drawing_id=cast(int, foreign_drawing.id),
    )

    owner = _member(db_session, int(project.company_id))
    outsider = _member(db_session, int(other_company.id))

    previous_auth = settings.auth_required
    previous_env = settings.app_env
    settings.auth_required = True
    settings.app_env = "production"
    try:
        owner_client = _auth_client(owner)
        created = owner_client.post(
            f"/api/drawings/{sample_pdf_drawing.id}/markups",
            json={**HIGHLIGHT, "inspection_run_id": run.id},
            headers=ORIGIN,
        )
        assert created.status_code == 201, created.text
        markup_id = created.json()["id"]
        assert created.json()["inspectionLayerId"] is not None

        foreign_create = owner_client.post(
            f"/api/drawings/{sample_pdf_drawing.id}/markups",
            json={**HIGHLIGHT, "inspection_run_id": foreign_run.id},
            headers=ORIGIN,
        )
        assert foreign_create.status_code == 404

        cross_drawing = owner_client.post(
            f"/api/drawings/{sample_pdf_drawing.id}/markups",
            json={**HIGHLIGHT, "inspection_run_id": other_run.id},
            headers=ORIGIN,
        )
        assert cross_drawing.status_code == 422

        outsider_client = _auth_client(outsider)
        assert (
            outsider_client.get(f"/api/drawings/{sample_pdf_drawing.id}/markups").status_code
            == 403
        )
        assert (
            outsider_client.get(
                f"/api/projects/{project.id}/inspections/runs/{run.id}"
            ).status_code
            == 403
        )
        assert (
            outsider_client.patch(
                f"/api/markups/{markup_id}",
                params={"inspection_type": "Civil"},
                json={"status": "Failed"},
                headers=ORIGIN,
            ).status_code
            == 403
        )

        second = owner_client.post(
            f"/api/drawings/{sample_pdf_drawing.id}/markups",
            json={**HIGHLIGHT, "inspection_run_id": run.id, "label": "Inspected"},
            headers=ORIGIN,
        )
        assert second.status_code == 201, second.text
        other_run_markup = DrawingMarkup(
            drawing_id=cast(int, other_drawing.id),
            page=1,
            kind="polyline",
            points_json=[[0.1, 0.1], [0.3, 0.3]],
            label="Inspected",
            status="Passed",
            created_by="tester",
            inspection_run_id=cast(int, other_run.id),
            is_inspection_highlight=True,
        )
        db_session.add(other_run_markup)
        db_session.commit()
        db_session.refresh(other_run_markup)

        cross_run = owner_client.delete(
            f"/api/markups/{other_run_markup.id}",
            params={"inspection_type": "Civil"},
            headers=ORIGIN,
        )
        assert cross_run.status_code == 422
    finally:
        settings.auth_required = previous_auth
        settings.app_env = previous_env
