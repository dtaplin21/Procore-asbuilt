"""AI / RAG degradation: fallback is allowed, but never silent."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Optional, TypeVar

import httpx

from errors import MissingAPIKey
from observability.request_id import get_request_id

logger = logging.getLogger("qcqa")

_degraded_var: ContextVar[Optional[list[dict[str, Any]]]] = ContextVar("degraded", default=None)

T = TypeVar("T")

_AI_FAILURE_TYPES: tuple[type[BaseException], ...] = (
    TimeoutError,
    ConnectionError,
    OSError,
    json.JSONDecodeError,
    KeyError,
    httpx.HTTPError,
    httpx.TimeoutException,
    MissingAPIKey,
)
try:
    import openai

    _AI_FAILURE_TYPES = _AI_FAILURE_TYPES + (
        openai.APIError,
        openai.OpenAIError,
    )
except Exception:  # pragma: no cover - openai optional at import time
    pass
AI_ERRORS = _AI_FAILURE_TYPES


def reset_degraded() -> None:
    _degraded_var.set([])


def mark_degraded(
    code: str = "AI_DEGRADED",
    message: str = "AI service used a fallback.",
    details: Optional[dict[str, Any]] = None,
    *,
    feature: str | None = None,
    model: str | None = None,
    error_type: str | None = None,
) -> None:
    """Record a fallback. The response is marked degraded and the fallback is logged."""
    resolved_feature = feature or str((details or {}).get("feature") or (details or {}).get("reason") or "ai")
    resolved_model = model if model is not None else (details or {}).get("model")
    resolved_error_type = error_type if error_type is not None else (details or {}).get("error_type")
    warning = {
        "code": code or "AI_DEGRADED",
        "feature": resolved_feature,
        "message": message,
    }
    if resolved_model:
        warning["model"] = resolved_model
    if resolved_error_type:
        warning["error_type"] = resolved_error_type

    logger.warning(
        "ai_degraded",
        extra={
            "code": warning["code"],
            "error_code": warning["code"],
            "feature": resolved_feature,
            "model": resolved_model,
            "error_type": resolved_error_type,
            "degraded_message": message,
            "details": details or {},
            "request_id": get_request_id(),
        },
    )
    current = _degraded_var.get()
    if current is None:
        current = []
        _degraded_var.set(current)
    current.append(warning)


def degraded_reasons() -> list[dict[str, Any]]:
    return list(_degraded_var.get() or [])


def degraded_meta() -> dict[str, Any] | None:
    """Response ``meta`` payload when any AI fallback ran on this request."""
    warnings = degraded_reasons()
    if not warnings:
        return None
    return {"degraded": True, "warnings": warnings}


def has_degraded_feature(feature: str) -> bool:
    return any(item.get("feature") == feature for item in degraded_reasons())


def attach_degraded_meta(payload: dict[str, Any]) -> dict[str, Any]:
    """Merge current degradation warnings into a response dict."""
    meta = degraded_meta()
    if meta is None:
        return payload
    existing = payload.get("meta")
    if isinstance(existing, dict):
        warnings = list(existing.get("warnings") or []) + list(meta["warnings"])
        payload["meta"] = {**existing, "degraded": True, "warnings": warnings}
    else:
        payload["meta"] = meta
    return payload


def _is_ai_failure(exc: BaseException) -> bool:
    from errors import AppError

    if isinstance(exc, AppError):
        return False
    if isinstance(exc, _AI_FAILURE_TYPES):
        return True
    # OpenAI / transport failures sometimes surface as generic Exception subclasses.
    name = exc.__class__.__module__ + "." + exc.__class__.__name__
    return name.startswith("openai.") or "httpx" in name or "httpcore" in name


async def with_ai_fallback(
    feature: str,
    call: Callable[[], Awaitable[T]],
    fallback: Callable[[], Awaitable[T]] | Callable[[], T],
    *,
    model: str | None = None,
    message: str | None = None,
) -> T:
    """Run an AI call; on AI failure, log ``ai_degraded`` and use the fallback."""
    try:
        return await call()
    except Exception as exc:
        if not _is_ai_failure(exc):
            raise
        mark_degraded(
            "AI_DEGRADED",
            message
            or f"{feature} used a fallback because the AI service failed.",
            feature=feature,
            model=model,
            error_type=type(exc).__name__,
        )
        result = fallback()
        if hasattr(result, "__await__"):
            return await result  # type: ignore[misc]
        return result  # type: ignore[return-value]


def with_ai_fallback_sync(
    feature: str,
    call: Callable[[], T],
    fallback: Callable[[], T],
    *,
    model: str | None = None,
    message: str | None = None,
) -> T:
    """Sync variant for the OpenAI Python SDK."""
    try:
        return call()
    except Exception as exc:
        if not _is_ai_failure(exc):
            raise
        mark_degraded(
            "AI_DEGRADED",
            message
            or f"{feature} used a fallback because the AI service failed.",
            feature=feature,
            model=model,
            error_type=type(exc).__name__,
        )
        return fallback()


async def with_ai_required(
    feature: str,
    call: Callable[[], Awaitable[T]],
    *,
    model: str | None = None,
) -> T:
    """Run an AI call; on failure raise ``AIUnavailable`` (no silent fallback)."""
    from errors import AIUnavailable

    try:
        return await call()
    except Exception as exc:
        if isinstance(exc, AIUnavailable):
            raise
        if not _is_ai_failure(exc):
            raise
        raise AIUnavailable(
            "The AI service is unavailable. Try again shortly.",
            details={
                "feature": feature,
                "model": model,
                "error_type": type(exc).__name__,
            },
        ) from exc


def with_ai_required_sync(
    feature: str,
    call: Callable[[], T],
    *,
    model: str | None = None,
) -> T:
    from errors import AIUnavailable

    try:
        return call()
    except Exception as exc:
        if isinstance(exc, AIUnavailable):
            raise
        if not _is_ai_failure(exc):
            raise
        raise AIUnavailable(
            "The AI service is unavailable. Try again shortly.",
            details={
                "feature": feature,
                "model": model,
                "error_type": type(exc).__name__,
            },
        ) from exc
