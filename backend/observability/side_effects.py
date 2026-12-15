"""Non-blocking side effects: failures are logged, never swallowed silently."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger("qcqa")

T = TypeVar("T")


def log_side_effect_failed(logger_: logging.Logger, code: str, **extra: Any) -> None:
    """Log a swallowed side effect. The request continues; the traceback is kept."""
    payload = {
        "code": code,
        "error_code": code,
        "side_effect": extra.pop("side_effect", code),
        **extra,
    }
    logger_.warning("side_effect_failed", extra=payload, exc_info=True)


def run_side_effect(
    name: str,
    fn: Callable[[], T],
    *,
    logger_: Optional[logging.Logger] = None,
    **context: Any,
) -> Optional[T]:
    """
    Run a side effect that must not block the main flow.

    On failure, log ``side_effect_failed`` with traceback and return ``None``.
    """
    log = logger_ or logger
    try:
        return fn()
    except Exception:
        payload = {
            "code": name,
            "error_code": name,
            "side_effect": name,
            **context,
        }
        log.warning("side_effect_failed", extra=payload, exc_info=True)
        return None
