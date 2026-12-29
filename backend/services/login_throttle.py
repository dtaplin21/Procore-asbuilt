"""In-process failed sign-in throttle keyed by email and client IP."""

from __future__ import annotations

import threading
import time

WINDOW_SECONDS = 15 * 60
MAX_FAILURES = 10

_lock = threading.Lock()
_failures: dict[tuple[str, str], list[float]] = {}


def _prune(stamps: list[float], now: float) -> list[float]:
    cutoff = now - WINDOW_SECONDS
    return [stamp for stamp in stamps if stamp > cutoff]


def is_blocked(email: str, ip: str) -> bool:
    key = (email, ip)
    now = time.time()
    with _lock:
        stamps = _prune(_failures.get(key, []), now)
        _failures[key] = stamps
        return len(stamps) >= MAX_FAILURES


def record_failure(email: str, ip: str) -> None:
    key = (email, ip)
    now = time.time()
    with _lock:
        stamps = _prune(_failures.get(key, []), now)
        stamps.append(now)
        _failures[key] = stamps


def clear_failures(email: str, ip: str) -> None:
    with _lock:
        _failures.pop((email, ip), None)


def reset_for_tests() -> None:
    with _lock:
        _failures.clear()
