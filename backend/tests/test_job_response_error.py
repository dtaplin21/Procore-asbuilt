"""JobResponse exposes failure as {code, message, details}."""

from __future__ import annotations

from datetime import datetime, timezone

from models.schemas import JobResponse


def test_job_response_builds_error_from_columns():
    response = JobResponse.model_validate(
        {
            "id": 1,
            "user_id": 1,
            "company_id": 1,
            "project_id": 1,
            "job_type": "inspection_match",
            "status": "failed",
            "error_code": "INSPECTION_NO_CANDIDATES",
            "error_message": "No location candidates were generated.",
            "error_details": {"region_count": 0},
            "created_at": datetime.now(timezone.utc),
        }
    )
    assert response.error is not None
    assert response.error.code == "INSPECTION_NO_CANDIDATES"
    assert response.error.message == "No location candidates were generated."
    assert response.error.details == {"region_count": 0}
    assert response.error_message == "No location candidates were generated."


def test_job_response_parses_legacy_json_error_message():
    response = JobResponse.model_validate(
        {
            "id": 2,
            "user_id": 1,
            "company_id": 1,
            "job_type": "drawing_render",
            "status": "failed",
            "error_message": '{"code":"JOB_FAILED","message":"Job failed","details":{"error_class":"RuntimeError"}}',
            "created_at": datetime.now(timezone.utc),
        }
    )
    assert response.error is not None
    assert response.error.code == "JOB_FAILED"
    assert response.error.message == "Job failed"
    assert response.error_message == "Job failed"
