from __future__ import annotations

import logging
from typing import Any


def log_side_effect_failed(logger: logging.Logger, code: str, **extra: Any) -> None:
    """Log a swallowed side effect. The request continues; the traceback is kept."""
    payload = {"code": code, "error_code": code, **extra}
    logger.warning("side_effect_failed", extra=payload, exc_info=True)
