from __future__ import annotations

import logging
from contextvars import ContextVar
from typing import Any, Optional

logger = logging.getLogger("qcqa")

_degraded_var: ContextVar[Optional[list[dict[str, Any]]]] = ContextVar("degraded", default=None)


def reset_degraded() -> None:
    _degraded_var.set([])


def mark_degraded(code: str, message: str, details: Optional[dict[str, Any]] = None) -> None:
    """Record a fallback. The response is marked degraded and the fallback is logged."""
    logger.warning(
        "ai_degraded",
        extra={"code": code, "error_code": code, "degraded_message": message, "details": details or {}},
    )
    current = _degraded_var.get()
    if current is None:
        current = []
        _degraded_var.set(current)
    current.append({"code": code, "message": message, "details": details or {}})


def degraded_reasons() -> list[dict[str, Any]]:
    return list(_degraded_var.get() or [])
