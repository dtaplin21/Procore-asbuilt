"""Regression tests for the source-review fixes."""

from __future__ import annotations

import uuid
from io import BytesIO
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from config import Settings, assert_production_ready
from models.models import Drawing, JobQueue, Project
from services.idempotency import begin_idempotent_operation
from services.inspection_matching_jobs import JOB_TYPE_INSPECTION_MATCH
from services.job_worker import _mark_job_completed
from services.storage import StorageService


def test_production_boot_requires_auth_secret_and_gcs() -> None:
    with pytest.raises(RuntimeError, match="AUTH_REQUIRED"):
        assert_production_ready(
            Settings(
                database_url="postgresql://u:p@localhost:5432/db",
                app_env="production",
                auth_required=False,
                session_secret="not-the-dev-default",
                storage_backend="gcs",
                gcs_uploads_bucket="uploads",
            )
        )


def test_development_boot_allows_open_gate() -> None:
    assert_production_ready(
        Settings(
            database_url="postgresql://u:p@localhost:5432/db",
            app_env="development",
            auth_required=False,
        )
    )


def test_same_idempotency_key_with_different_payload_is_rejected(db_session: Session) -> None:
    key = f"key-{uuid.uuid4().hex[:8]}"
    scope = f"drawing_upload:1:upload"
    begin_idempotent_operation(
        db_session,
        scope=scope,
        idempotency_key=key,
        request_payload={"checksum": "aaa"},
    )
    with pytest.raises(Exception, match="different request payload"):
        begin_idempotent_operation(
            db_session,
            scope=scope,
            idempotency_key=key,
            request_payload={"checksum": "bbb"},
        )


def test_completed_job_is_not_overwritten_after_lease_failure(db_session: Session, project: Project) -> None:
    from models.models import User, UserCompany

    user = User(email=f"lease-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add(user)
    db_session.flush()
    db_session.add(UserCompany(user_id=user.id, company_id=project.company_id))
    job = JobQueue(
        user_id=user.id,
        company_id=cast(int, project.company_id),
        project_id=cast(int, project.id),
        job_type=JOB_TYPE_INSPECTION_MATCH,
        status="failed",
        input_data={"inspection_run_id": 1},
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    assert _mark_job_completed(db_session, cast(int, job.id)) is False
    db_session.refresh(job)
    assert job.status == "failed"


def test_repeat_evidence_upload_reuses_the_run_evidence(
    client: TestClient,
    db_session: Session,
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    from services import evidence_file_storage

    monkeypatch.setattr(evidence_file_storage, "EVIDENCE_STORAGE_ROOT", tmp_path)
    drawing = Drawing(
        project_id=project.id,
        source="upload",
        name="master.pdf",
        storage_key=None,
        content_type="application/pdf",
        index_status="ready",
    )
    db_session.add(drawing)
    db_session.commit()
    db_session.refresh(drawing)

    storage = StorageService(db_session)
    run = storage.create_inspection_run(
        project_id=cast(int, project.id),
        master_drawing_id=cast(int, drawing.id),
        evidence_id=None,
        inspection_type="fire_protection",
    )
    url = f"/api/projects/{project.id}/inspections/runs/{run.id}/evidence"
    from tests.conftest import _create_minimal_pdf

    pdf = _create_minimal_pdf()
    first = client.post(
        url,
        files={"file": ("report.pdf", BytesIO(pdf), "application/pdf")},
        headers={"Idempotency-Key": "repeat-evidence-1"},
    )
    assert first.status_code == 200, first.text
    second = client.post(
        url,
        files={"file": ("report.pdf", BytesIO(pdf), "application/pdf")},
        headers={"Idempotency-Key": "repeat-evidence-2"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["evidence_id"] == first.json()["evidence_id"]

    listed = client.get(f"/api/projects/{project.id}/inspections/runs")
    assert listed.status_code == 200
    match = next(item for item in listed.json()["items"] if item["id"] == run.id)
    assert match["status"] != "failed"


def test_create_run_without_skip_pipeline_stays_queued(
    client: TestClient,
    db_session: Session,
    project: Project,
) -> None:
    drawing = Drawing(
        project_id=project.id,
        source="upload",
        name="master.pdf",
        storage_key=None,
        content_type="application/pdf",
    )
    db_session.add(drawing)
    db_session.commit()
    db_session.refresh(drawing)

    response = client.post(
        f"/api/projects/{project.id}/inspections/runs",
        json={"master_drawing_id": drawing.id, "skip_pipeline": False},
        headers={"Idempotency-Key": f"run-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "queued"
