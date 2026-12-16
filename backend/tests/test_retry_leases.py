"""Leases that make a retry safe after a crash."""

from datetime import datetime, timedelta, timezone

from services.idempotency import lock_has_expired
from services.job_lease import JOB_PROCESSING_LEASE, processing_lease_expired


def test_in_progress_idempotency_key_expires_with_its_lease():
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    assert lock_has_expired("in_progress", now - timedelta(minutes=1), now) is True
    assert lock_has_expired("in_progress", now + timedelta(minutes=5), now) is False
    assert lock_has_expired("in_progress", None, now) is True
    assert lock_has_expired("completed", now - timedelta(hours=1), now) is False


def test_processing_job_lease_expires_when_the_worker_disappears():
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    assert processing_lease_expired(None, now=now) is True
    assert processing_lease_expired(now - JOB_PROCESSING_LEASE - timedelta(seconds=1), now=now) is True
    assert processing_lease_expired(now - timedelta(minutes=1), now=now) is False
