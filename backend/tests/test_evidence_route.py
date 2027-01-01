"""End-to-end test of POST /api/projects/{project_id}/inspections/runs/{run_id}/evidence.

Inspection run upload stores the file and does not enqueue AI analysis or create
provisional overlays.
"""

from __future__ import annotations

from io import BytesIO
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from models.drawing_overlay import DrawingOverlay
from models.models import Drawing, JobQueue
from services.inspection_matching_jobs import JOB_TYPE_INSPECTION_MATCH
from services.storage import StorageService


def _rect_geometry(
    x: float = 0.05,
    y: float = 0.06,
    width: float = 0.08,
    height: float = 0.09,
) -> dict[str, float | str]:
    return {"type": "rect", "x": x, "y": y, "width": width, "height": height}


def _insert_region(
    storage: StorageService,
    master_drawing_id: int,
    label: str,
    *,
    inspection_type_tags: list[str] | None = None,
    location_tags: list[str] | None = None,
) -> None:
    storage.create_drawing_region(
        master_drawing_id,
        label=label,
        geometry=_rect_geometry(),
        inspection_type_tags=inspection_type_tags,
        location_tags=location_tags,
    )


@pytest.fixture
def master_drawing(db_session: Session, project) -> Drawing:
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
    return drawing


@pytest.fixture
def evidence_upload_setup(
    db_session: Session,
    project,
    master_drawing: Drawing,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
):
    from services import evidence_file_storage

    monkeypatch.setattr(evidence_file_storage, "EVIDENCE_STORAGE_ROOT", tmp_path)

    storage = StorageService(db_session)
    run = storage.create_inspection_run(
        project_id=cast(int, project.id),
        master_drawing_id=cast(int, master_drawing.id),
        evidence_id=None,
        inspection_type="fire_protection",
    )
    return project, master_drawing, run, storage, db_session


def _upload_url(project_id: int, run_id: int) -> str:
    return f"/api/projects/{project_id}/inspections/runs/{run_id}/evidence"


class TestEvidenceUploadHappyPath:
    def test_upload_persists_evidence_without_ai_analysis(
        self,
        client: TestClient,
        evidence_upload_setup,
    ) -> None:
        project, master_drawing, run, storage, db_session = evidence_upload_setup
        master_id = cast(int, master_drawing.id)

        _insert_region(
            storage,
            master_id,
            "region_a",
            inspection_type_tags=["Underground Fire Water Rough In"],
            location_tags=["Utility MR"],
        )

        response = client.post(
            _upload_url(cast(int, project.id), cast(int, run.id)),
            files={"file": ("report.pdf", BytesIO(b"%PDF-1.4 fake pdf bytes"), "application/pdf")},
            headers={"Idempotency-Key": "evidence-happy-path"},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["evidence_id"] > 0
        assert body["overlays_created"] == 0
        assert body["unresolved_count"] == 0
        assert body["overlay_ids"] == []

        db_session.refresh(run)
        assert run.status == "complete"
        assert run.evidence_id == body["evidence_id"]

        job = (
            db_session.query(JobQueue)
            .filter(
                JobQueue.job_type == JOB_TYPE_INSPECTION_MATCH,
                JobQueue.project_id == cast(int, project.id),
            )
            .order_by(JobQueue.id.desc())
            .first()
        )
        assert job is None

        overlay_count = (
            db_session.query(DrawingOverlay)
            .filter_by(inspection_run_id=run.id)
            .count()
        )
        assert overlay_count == 0

    def test_response_reports_untagged_region_count(
        self,
        client: TestClient,
        evidence_upload_setup,
    ) -> None:
        project, master_drawing, run, storage, _db_session = evidence_upload_setup
        master_id = cast(int, master_drawing.id)

        _insert_region(
            storage,
            master_id,
            "tagged",
            inspection_type_tags=["Final"],
            location_tags=["Roof"],
        )
        storage.create_drawing_region(master_id, label="untagged_one", geometry=_rect_geometry())
        storage.create_drawing_region(master_id, label="untagged_two", geometry=_rect_geometry())

        response = client.post(
            _upload_url(cast(int, project.id), cast(int, run.id)),
            files={"file": ("report.pdf", BytesIO(b"fake"), "application/pdf")},
            headers={"Idempotency-Key": "evidence-untagged-regions"},
        )
        assert response.status_code == 200
        assert response.json()["untagged_region_count"] == 2


class TestEvidenceUploadValidation:
    def test_unsupported_file_type_returns_415(
        self,
        client: TestClient,
        evidence_upload_setup,
    ) -> None:
        project, _master_drawing, run, _storage, _db_session = evidence_upload_setup

        response = client.post(
            _upload_url(cast(int, project.id), cast(int, run.id)),
            files={
                "file": (
                    "notes.docx",
                    BytesIO(b"fake"),
                    "application/vnd.openxmlformats",
                )
            },
            headers={"Idempotency-Key": "evidence-bad-type"},
        )
        assert response.status_code == 415
        assert response.json()["error"]["code"] == "UPLOAD_TYPE_NOT_ALLOWED"

    def test_empty_file_returns_400(
        self,
        client: TestClient,
        evidence_upload_setup,
    ) -> None:
        project, _master_drawing, run, _storage, db_session = evidence_upload_setup

        response = client.post(
            _upload_url(cast(int, project.id), cast(int, run.id)),
            files={"file": ("report.pdf", BytesIO(b""), "application/pdf")},
            headers={"Idempotency-Key": "evidence-empty-file"},
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "UPLOAD_INVALID"

        db_session.refresh(run)
        assert run.status == "failed"
        assert run.error_message is not None


if __name__ == "__main__":
    import sys

    sys.exit(pytest.main([__file__, "-v"]))
