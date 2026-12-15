"""Non-blocking side effects: log failures, never silent pass."""

from __future__ import annotations

import logging

from observability.side_effects import log_side_effect_failed, run_side_effect
from services.procore_connection_store import mark_connection_sync_status
from services.procore_sync_scheduler import try_enqueue_procore_inspection_sync


def test_run_side_effect_returns_value_on_success():
    assert run_side_effect("DEMO", lambda: 42) == 42


def test_run_side_effect_logs_and_returns_none(caplog):
    def boom():
        raise RuntimeError("enqueue failed")

    with caplog.at_level(logging.WARNING, logger="qcqa"):
        assert run_side_effect("PROCORE_SYNC_ENQUEUE_FAILED", boom, company_id=9) is None

    record = next(item for item in caplog.records if item.getMessage() == "side_effect_failed")
    assert record.levelno == logging.WARNING
    assert record.side_effect == "PROCORE_SYNC_ENQUEUE_FAILED"
    assert record.company_id == 9
    assert record.exc_info is not None


def test_log_side_effect_failed_keeps_code_and_side_effect(caplog):
    logger = logging.getLogger("qcqa.side")
    with caplog.at_level(logging.WARNING, logger="qcqa.side"):
        try:
            raise RuntimeError("x")
        except RuntimeError:
            log_side_effect_failed(logger, "PROCORE_SYNC_ENQUEUE_FAILED", company_id=3)
    record = next(item for item in caplog.records if item.getMessage() == "side_effect_failed")
    assert record.code == "PROCORE_SYNC_ENQUEUE_FAILED"
    assert record.side_effect == "PROCORE_SYNC_ENQUEUE_FAILED"
    assert record.exc_info is not None


def test_try_enqueue_marks_enqueue_failed_on_exception(db_session, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from models.models import Company, ProcoreConnection, User

    suffix = uuid4().hex[:8]
    company = Company(name="Side Effect Co", procore_company_id=f"se-co-{suffix}")
    db_session.add(company)
    db_session.flush()

    user = User(email=f"side-{suffix}@example.local")
    db_session.add(user)
    db_session.flush()

    procore_user_id = f"pc-side-{suffix}"
    conn = ProcoreConnection(
        company_id=company.id,
        procore_user_id=procore_user_id,
        access_token="a",
        refresh_token="r",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        is_active=True,
    )
    db_session.add(conn)
    db_session.commit()

    def boom(*_a, **_k):
        raise RuntimeError("queue down")

    monkeypatch.setattr(
        "services.procore_sync_scheduler.enqueue_procore_inspection_sync_job",
        boom,
    )

    result = try_enqueue_procore_inspection_sync(
        db_session,
        company_id=int(company.id),
        procore_user_id=procore_user_id,
    )
    assert result is None

    db_session.refresh(conn)
    assert conn.sync_status == "enqueue_failed"
    assert conn.sync_error_message
    assert "Sync Now" in (conn.sync_error_message or "")


def test_mark_connection_sync_status(db_session):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from models.models import Company, ProcoreConnection

    suffix = uuid4().hex[:8]
    company = Company(name="Mark Sync Co", procore_company_id=f"ms-co-{suffix}")
    db_session.add(company)
    db_session.flush()
    procore_user_id = f"pc-mark-{suffix}"
    conn = ProcoreConnection(
        company_id=company.id,
        procore_user_id=procore_user_id,
        access_token="a",
        refresh_token="r",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        is_active=True,
    )
    db_session.add(conn)
    db_session.commit()

    updated = mark_connection_sync_status(
        db_session,
        company_id=int(company.id),
        procore_user_id=procore_user_id,
        sync_status="enqueue_failed",
        sync_error_message="retry",
    )
    assert updated is not None
    assert updated.sync_status == "enqueue_failed"
    assert updated.sync_error_message == "retry"
