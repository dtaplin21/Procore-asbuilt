"""Structured job failure columns and placement AppError codes."""

from __future__ import annotations

import asyncio
from typing import Any, cast
from unittest.mock import MagicMock, patch

from errors import InspectionPlacementError, job_failure_fields
from models.models import JobQueue
from services.inspection_matching_jobs import JOB_TYPE_INSPECTION_MATCH
from services.inspection_placement_errors import INSPECTION_NO_CANDIDATES
from services.job_worker import process_one_job


def test_job_failure_fields_for_placement_error():
    exc = InspectionPlacementError(
        INSPECTION_NO_CANDIDATES,
        "No location candidates were generated.",
    )
    fields = job_failure_fields(exc)
    assert fields["code"] == INSPECTION_NO_CANDIDATES
    assert fields["message"] == "No location candidates were generated."
    assert isinstance(exc, Exception)


def test_process_one_job_stores_app_error_columns():
    job = MagicMock(spec=JobQueue)
    job.id = 11
    job.job_type = JOB_TYPE_INSPECTION_MATCH
    job.project_id = 3
    job.status = "processing"
    job.input_data = {"inspection_run_id": 99, "project_id": 3}

    async def _boom(_job: JobQueue) -> None:
        raise InspectionPlacementError(
            INSPECTION_NO_CANDIDATES,
            "No location candidates were generated.",
        )

    db = MagicMock()
    with patch("services.job_worker.SessionLocal", return_value=db), patch(
        "services.job_worker._claim_pending_job", return_value=job
    ), patch("services.job_worker.handle_job", new=_boom), patch(
        "services.job_worker._mark_job_failed"
    ) as mark_failed, patch(
        "services.job_worker.finalize_inspection_run_for_job_failure"
    ) as finalize, patch(
        "services.job_worker.log_job_status_transition"
    ):
        assert asyncio.run(process_one_job()) is True

    mark_failed.assert_called_once()
    kwargs = mark_failed.call_args.kwargs
    assert kwargs["code"] == INSPECTION_NO_CANDIDATES
    assert kwargs["message"] == "No location candidates were generated."
    assert kwargs["details"] == {}
    finalize.assert_called_once()
    assert finalize.call_args.kwargs["code"] == INSPECTION_NO_CANDIDATES


def test_process_one_job_unexpected_failure_hides_raw_exception():
    job = MagicMock(spec=JobQueue)
    job.id = 12
    job.job_type = "drawing_render"
    job.project_id = 3
    job.status = "processing"
    job.input_data = {"drawing_id": 1}

    async def _boom(_job: JobQueue) -> None:
        raise RuntimeError("secret stack detail")

    db = MagicMock()
    with patch("services.job_worker.SessionLocal", return_value=db), patch(
        "services.job_worker._claim_pending_job", return_value=job
    ), patch("services.job_worker.handle_job", new=_boom), patch(
        "services.job_worker._mark_job_failed"
    ) as mark_failed, patch(
        "services.job_worker.log_job_status_transition"
    ):
        assert asyncio.run(process_one_job()) is True

    kwargs = mark_failed.call_args.kwargs
    assert kwargs["code"] == "JOB_FAILED"
    assert kwargs["message"] == "The job failed unexpectedly."
    assert kwargs["details"] == {"exception_type": "RuntimeError"}
    assert "secret" not in cast(str, kwargs["message"])
