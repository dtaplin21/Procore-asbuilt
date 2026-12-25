"""Visibility lease for claimed jobs.

A worker that dies after claiming a job must not leave that job in ``processing``
forever. Callers treat a claim older than the lease as expired, the same way a
queue makes a message visible again after the consumer disappears.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

JOB_PROCESSING_LEASE = timedelta(minutes=30)
JOB_HEARTBEAT_INTERVAL_SECONDS = 60


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def processing_lease_expired(
    started_at: datetime | None,
    *,
    now: datetime | None = None,
    lease: timedelta = JOB_PROCESSING_LEASE,
) -> bool:
    current = as_utc(now or datetime.now(timezone.utc))
    started = as_utc(started_at)
    if current is None or started is None:
        return True
    return started <= current - lease
