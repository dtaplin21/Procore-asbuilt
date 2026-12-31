from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from services.inspection_placement_errors import (
    INSPECTION_INVALID_SCOPE,
    INSPECTION_NO_ANCHOR_BBOX,
    INSPECTION_NO_ANCHOR_INTERSECTING_LINE,
    INSPECTION_NO_CANDIDATES,
    INSPECTION_NO_FUSED_WINNER,
    INSPECTION_NO_MASTER_SHEET_LINE,
    MASTER_SHEET_GRAPH_MISSING,
    MASTER_SHEET_LINES_NOT_PLACABLE,
)

logger = logging.getLogger("qcqa")

PLACEMENT_ERROR_CODES = frozenset(
    {
        INSPECTION_NO_CANDIDATES,
        INSPECTION_NO_FUSED_WINNER,
        INSPECTION_NO_ANCHOR_BBOX,
        INSPECTION_NO_MASTER_SHEET_LINE,
        INSPECTION_NO_ANCHOR_INTERSECTING_LINE,
        INSPECTION_INVALID_SCOPE,
        MASTER_SHEET_GRAPH_MISSING,
        MASTER_SHEET_LINES_NOT_PLACABLE,
        "INSPECTION_PLACEMENT_FAILED",
    }
)

# Every server-emitted code. Mirrored in client/src/lib/errorCodes.ts.
ERROR_CODES: frozenset[str] = frozenset(
    {
        "BAD_REQUEST",
        "VALIDATION_ERROR",
        "UNAUTHENTICATED",
        "FORBIDDEN",
        "NOT_FOUND",
        "CONFLICT",
        "PAYLOAD_TOO_LARGE",
        "UNSUPPORTED_MEDIA_TYPE",
        "RATE_LIMITED",
        "INTERNAL_ERROR",
        "DB_ERROR",
        "SERVICE_UNAVAILABLE",
        "HTTP_ERROR",
        "PROJECT_NOT_FOUND",
        "DRAWING_NOT_FOUND",
        "INSPECTION_RUN_NOT_FOUND",
        "UPLOAD_INVALID",
        "UPLOAD_TOO_LARGE",
        "UPLOAD_TYPE_NOT_ALLOWED",
        "PROCORE_NOT_CONNECTED",
        "PROCORE_AUTH_EXPIRED",
        "PROCORE_RATE_LIMITED",
        "PROCORE_OAUTH_ERROR",
        "PROCORE_OAUTH_STATE_INVALID",
        "PROCORE_TOKEN_REFRESH_CONFLICT",
        "UPSTREAM_UNREACHABLE",
        "UPSTREAM_ERROR",
        "EXTERNAL_SERVICE_ERROR",
        "JOB_FAILED",
        "JOB_TIMEOUT",
        "AI_UNAVAILABLE",
        "AI_DEGRADED",
    }
) | PLACEMENT_ERROR_CODES

# Status and source for the client mirror. Client-only codes are never emitted by the server.
ERROR_REGISTRY: Dict[str, Dict[str, Any]] = {
    "BAD_REQUEST": {"status": 400, "source": "server"},
    "VALIDATION_ERROR": {"status": 422, "source": "server"},
    "UNAUTHENTICATED": {"status": 401, "source": "server"},
    "FORBIDDEN": {"status": 403, "source": "server"},
    "NOT_FOUND": {"status": 404, "source": "server"},
    "CONFLICT": {"status": 409, "source": "server"},
    "PAYLOAD_TOO_LARGE": {"status": 413, "source": "server"},
    "UNSUPPORTED_MEDIA_TYPE": {"status": 415, "source": "server"},
    "RATE_LIMITED": {"status": 429, "source": "server"},
    "INTERNAL_ERROR": {"status": 500, "source": "server"},
    "DB_ERROR": {"status": 500, "source": "server"},
    "SERVICE_UNAVAILABLE": {"status": 503, "source": "server"},
    "HTTP_ERROR": {"status": None, "source": "server"},
    "PROJECT_NOT_FOUND": {"status": 404, "source": "server"},
    "DRAWING_NOT_FOUND": {"status": 404, "source": "server"},
    "INSPECTION_RUN_NOT_FOUND": {"status": 404, "source": "server"},
    "UPLOAD_INVALID": {"status": 400, "source": "server"},
    "UPLOAD_TOO_LARGE": {"status": 413, "source": "server"},
    "UPLOAD_TYPE_NOT_ALLOWED": {"status": 415, "source": "server"},
    "PROCORE_NOT_CONNECTED": {"status": 404, "source": "server"},
    "PROCORE_AUTH_EXPIRED": {"status": 401, "source": "server"},
    "PROCORE_RATE_LIMITED": {"status": 429, "source": "server"},
    "PROCORE_OAUTH_ERROR": {"status": 400, "source": "server"},
    "PROCORE_OAUTH_STATE_INVALID": {"status": 400, "source": "server"},
    "PROCORE_TOKEN_REFRESH_CONFLICT": {"status": 409, "source": "server"},
    "UPSTREAM_UNREACHABLE": {"status": 502, "source": "server"},
    "UPSTREAM_ERROR": {"status": 502, "source": "server"},
    "EXTERNAL_SERVICE_ERROR": {"status": 502, "source": "server"},
    "INSPECTION_NO_CANDIDATES": {"status": 422, "source": "server"},
    "INSPECTION_NO_FUSED_WINNER": {"status": 422, "source": "server"},
    "INSPECTION_NO_ANCHOR_BBOX": {"status": 422, "source": "server"},
    "INSPECTION_NO_MASTER_SHEET_LINE": {"status": 422, "source": "server"},
    "INSPECTION_NO_ANCHOR_INTERSECTING_LINE": {"status": 422, "source": "server"},
    "INSPECTION_INVALID_SCOPE": {"status": 422, "source": "server"},
    "MASTER_SHEET_GRAPH_MISSING": {"status": 422, "source": "server"},
    "MASTER_SHEET_LINES_NOT_PLACABLE": {"status": 422, "source": "server"},
    "INSPECTION_PLACEMENT_FAILED": {"status": 422, "source": "server"},
    "JOB_FAILED": {"status": None, "source": "server"},
    "JOB_TIMEOUT": {"status": None, "source": "server"},
    "AI_UNAVAILABLE": {"status": 503, "source": "server"},
    "AI_DEGRADED": {"status": None, "source": "server"},
    "NETWORK_ERROR": {"status": None, "source": "client"},
    "NETWORK_OFFLINE": {"status": None, "source": "client"},
    "TIMEOUT": {"status": None, "source": "client"},
    "INVALID_RESPONSE": {"status": None, "source": "client"},
}

STATUS_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "BAD_REQUEST",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    503: "SERVICE_UNAVAILABLE",
}


class AppError(Exception):
    status_code: int = 500
    code: str = "INTERNAL_ERROR"
    default_message: str = "Something went wrong."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        code: str | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        self.headers = headers
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        super().__init__(self.message)


class BadRequest(AppError):
    status_code, code, default_message = 400, "BAD_REQUEST", "Bad request."


class Unauthenticated(AppError):
    status_code, code, default_message = 401, "UNAUTHENTICATED", "Please sign in."


class Forbidden(AppError):
    status_code, code, default_message = 403, "FORBIDDEN", "You don't have access to this."


class NotFound(AppError):
    status_code, code, default_message = 404, "NOT_FOUND", "Not found."


class Conflict(AppError):
    status_code, code, default_message = 409, "CONFLICT", "This conflicts with the current state."


class RateLimited(AppError):
    status_code, code, default_message = 429, "RATE_LIMITED", "Too many attempts. Try again later."


class DomainValidationError(AppError):
    status_code, code, default_message = 422, "VALIDATION_ERROR", "Some fields are invalid."


class ProjectNotFound(NotFound):
    code, default_message = "PROJECT_NOT_FOUND", "Project not found."


class DrawingNotFound(NotFound):
    code, default_message = "DRAWING_NOT_FOUND", "Drawing not found."


class InspectionRunNotFound(NotFound):
    code, default_message = "INSPECTION_RUN_NOT_FOUND", "Inspection run not found."


class UploadInvalid(BadRequest):
    code, default_message = "UPLOAD_INVALID", "This file can't be uploaded."


class UploadTooLarge(AppError):
    status_code, code, default_message = 413, "UPLOAD_TOO_LARGE", "File is too large."


class UploadTypeNotAllowed(AppError):
    status_code, code, default_message = 415, "UPLOAD_TYPE_NOT_ALLOWED", "File type not allowed."


class ProcoreNotConnected(AppError):
    status_code, code, default_message = 404, "PROCORE_NOT_CONNECTED", "No Procore connection found."


class ProcoreAuthExpired(AppError):
    status_code, code, default_message = 401, "PROCORE_AUTH_EXPIRED", "Your Procore session expired. Reconnect Procore."


class ProcoreRateLimited(AppError):
    status_code, code, default_message = 429, "PROCORE_RATE_LIMITED", "Procore is rate limiting requests. Try again shortly."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        code: str | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
        retry_after_seconds: Optional[int] = None,
        retry_after: Optional[str] = None,
    ) -> None:
        merged_details = dict(details or {})
        header = retry_after or (str(retry_after_seconds) if retry_after_seconds is not None else None)
        if retry_after_seconds is not None:
            merged_details["retry_after_seconds"] = retry_after_seconds
        merged_headers = dict(headers or {})
        if header:
            merged_headers.setdefault("Retry-After", header)
        super().__init__(
            message,
            details=merged_details or None,
            code=code,
            status_code=status_code,
            headers=merged_headers or None,
        )


class ProcoreOAuthError(AppError):
    status_code, code, default_message = 400, "PROCORE_OAUTH_ERROR", "Procore sign-in failed."


class ProcoreOAuthStateInvalid(AppError):
    status_code, code, default_message = 400, "PROCORE_OAUTH_STATE_INVALID", "Procore sign-in state is invalid."


class ProcoreTokenRefreshConflict(Conflict):
    code, default_message = "PROCORE_TOKEN_REFRESH_CONFLICT", "Procore token refresh is already in progress."


class ExternalServiceError(AppError):
    status_code, code, default_message = 502, "EXTERNAL_SERVICE_ERROR", "An external service failed."


class AIUnavailable(AppError):
    status_code, code, default_message = 503, "AI_UNAVAILABLE", "The AI service is unavailable. Try again shortly."


class MissingAPIKey(Exception):
    """Raised by a real OpenAI client when ``OPENAI_API_KEY`` is not configured."""


class InspectionPlacementError(AppError):
    """Strict-mode placement failure. ``code`` is the specific placement code."""

    status_code, code, default_message = 422, "INSPECTION_PLACEMENT_FAILED", "Inspection placement could not be completed."

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details, status_code=422)

    def format_message(self) -> str:
        """Legacy ``[CODE] message`` form for logs and older callers."""
        return f"[{self.code}] {self.message}"


def app_error(
    status_code: int,
    message: str,
    *,
    code: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    retry_after_seconds: Optional[int] = None,
    retry_after: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
) -> AppError:
    """Build a typed error while routes move onto the AppError subclasses."""
    resolved_code = code or STATUS_CODES.get(
        status_code,
        "INTERNAL_ERROR" if status_code >= 500 else "HTTP_ERROR",
    )
    if resolved_code not in ERROR_CODES:
        logger.error(
            "unregistered_error_code",
            extra={"code": resolved_code, "error_code": resolved_code},
        )
    merged_headers = dict(headers or {})
    header = retry_after or (str(retry_after_seconds) if retry_after_seconds is not None else None)
    if header and status_code in (429, 503):
        merged_headers.setdefault("Retry-After", header)
    if status_code >= 500:
        logger.error(
            "server_error",
            extra={
                "code": resolved_code,
                "error_code": resolved_code,
                "status_code": status_code,
                "internal_message": message,
            },
            exc_info=True,
        )
    return AppError(
        message,
        status_code=status_code,
        code=resolved_code,
        details=details,
        headers=merged_headers or None,
    )


def app_error_from_http(status_code: int = 500, detail: Any = "Request failed") -> AppError:
    """Convert a status and detail into an AppError. Used while routes move off HTTPException."""
    if isinstance(detail, str) and detail.strip():
        message = detail.strip()
        details = None
    elif isinstance(detail, dict):
        message = str(detail.get("message") or "Request failed")
        details = detail
    else:
        message = "Request failed"
        details = None
    code = None
    lowered = message.lower()
    if status_code == 404 and "procore connection" in lowered:
        code = "PROCORE_NOT_CONNECTED"
    elif status_code == 404 and "project" in lowered and "not found" in lowered:
        code = "PROJECT_NOT_FOUND"
    elif (
        status_code == 404
        and "drawing" in lowered
        and "not found" in lowered
        and "region" not in lowered
    ):
        code = "DRAWING_NOT_FOUND"
    elif status_code == 404 and "inspection run" in lowered and "not found" in lowered:
        code = "INSPECTION_RUN_NOT_FOUND"
    return app_error(status_code, message, code=code, details=details)


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    name = exc.__class__.__name__.lower()
    return "timeout" in name or name == "deadlineexceeded"


def job_failure_fields(exc: BaseException) -> dict[str, Any]:
    """User-facing job failure fields. Raw exception text stays in logs only."""
    if isinstance(exc, AppError):
        return {
            "code": exc.code,
            "message": exc.message,
            "details": dict(exc.details or {}),
        }
    if _is_timeout(exc):
        return {
            "code": "JOB_TIMEOUT",
            "message": "The job timed out.",
            "details": {"exception_type": exc.__class__.__name__},
        }
    return {
        "code": "JOB_FAILED",
        "message": "The job failed unexpectedly.",
        "details": {"exception_type": exc.__class__.__name__},
    }


def structured_job_error(exc: BaseException) -> str:
    """Persist a job/run failure as JSON with code, message, and details."""
    payload = job_failure_fields(exc)
    return json.dumps(payload, separators=(",", ":"))


def parse_stored_failure(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    """Parse a legacy JSON failure blob into ``{code, message, details}``."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text.startswith("{"):
        return {"code": "JOB_FAILED", "message": text, "details": {}}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"code": "JOB_FAILED", "message": text, "details": {}}
    if not isinstance(parsed, dict):
        return {"code": "JOB_FAILED", "message": text, "details": {}}
    code = parsed.get("code")
    message = parsed.get("message")
    details = parsed.get("details")
    return {
        "code": code if isinstance(code, str) and code else "JOB_FAILED",
        "message": message if isinstance(message, str) and message.strip() else "Job failed",
        "details": details if isinstance(details, dict) else {},
    }


def job_error_payload(
    *,
    status: Optional[str] = None,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
    error_details: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Build the API failure object for a job row."""
    if error_code:
        return {
            "code": error_code,
            "message": (error_message or "Job failed").strip() or "Job failed",
            "details": dict(error_details or {}),
        }
    if status == "failed" or error_message:
        return parse_stored_failure(error_message)
    return None


def stored_failure(code: str, message: str, details: Optional[Dict[str, Any]] = None) -> str:
    """Persist a job or run failure as JSON."""
    text = (message or "").strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and parsed.get("code") and parsed.get("message"):
            return text
    return json.dumps(
        {"code": code, "message": text or "Job failed", "details": details or {}},
        separators=(",", ":"),
    )


def public_error_message(raw: Optional[str]) -> Optional[str]:
    """Return the human message from a stored structured job error, or the legacy text."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text.startswith("{"):
        return raw
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return raw
    if isinstance(parsed, dict) and isinstance(parsed.get("message"), str) and parsed["message"].strip():
        return parsed["message"]
    return raw
