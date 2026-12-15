from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from observability.request_id import get_request_id

logger = logging.getLogger("qcqa")

# Stable API error codes. Once shipped, a code keeps its meaning.
# Mirrored in client/src/lib/errorCodes.ts. Keep the two files in sync.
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
    "INSPECTION_NO_CANDIDATES": {"status": None, "source": "server"},
    "INSPECTION_NO_FUSED_WINNER": {"status": None, "source": "server"},
    "INSPECTION_NO_ANCHOR_BBOX": {"status": None, "source": "server"},
    "INSPECTION_NO_MASTER_SHEET_LINE": {"status": None, "source": "server"},
    "INSPECTION_NO_ANCHOR_INTERSECTING_LINE": {"status": None, "source": "server"},
    "INSPECTION_INVALID_SCOPE": {"status": None, "source": "server"},
    "MASTER_SHEET_GRAPH_MISSING": {"status": None, "source": "server"},
    "MASTER_SHEET_LINES_NOT_PLACABLE": {"status": None, "source": "server"},
    "INSPECTION_PLACEMENT_FAILED": {"status": None, "source": "server"},
    "JOB_FAILED": {"status": None, "source": "server"},
    "JOB_TIMEOUT": {"status": None, "source": "server"},
    "AI_UNAVAILABLE": {"status": 502, "source": "server"},
    "AI_DEGRADED": {"status": None, "source": "server"},
    "IDEMPOTENCY_KEY_REQUIRED": {"status": 400, "source": "server"},
    "REQUEST_IN_PROGRESS": {"status": 409, "source": "server"},
    "RAG_EMBEDDING_FALLBACK": {"status": None, "source": "server"},
    "PROCORE_MATCH_AI_FALLBACK": {"status": None, "source": "server"},
    "NOTES_CONFLICT_CHECK_SKIPPED": {"status": None, "source": "server"},
    "PROCORE_SYNC_ENQUEUE_FAILED": {"status": None, "source": "server"},
    "PROCORE_TOKEN_REFRESH_FAILED": {"status": None, "source": "server"},
    "NETWORK_ERROR": {"status": None, "source": "client"},
    "NETWORK_OFFLINE": {"status": None, "source": "client"},
    "TIMEOUT": {"status": None, "source": "client"},
    "INVALID_RESPONSE": {"status": None, "source": "client"},
}

ERROR_CODES = set(ERROR_REGISTRY)

STATUS_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    502: "UPSTREAM_ERROR",
    503: "SERVICE_UNAVAILABLE",
}

GENERIC_5XX_MESSAGES = {
    500: "Internal server error",
    502: "Upstream service returned an error",
    503: "Service unavailable",
}


@dataclass
class AppError(Exception):
    """Typed error raised by routes and services and formatted at the API boundary."""

    message: str
    status_code: int = 500
    code: str = "INTERNAL_ERROR"
    details: Dict[str, Any] = field(default_factory=dict)
    retry_after_seconds: Optional[int] = None
    retry_after: Optional[str] = None

    def to_response(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "request_id": get_request_id() or "",
        }
        if self.details:
            payload["details"] = self.details
        return payload


class ProcoreNotConnected(AppError):
    def __init__(self, message: str = "No Procore connection found", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, status_code=404, code="PROCORE_NOT_CONNECTED", details=details or {})


class ProcoreAuthExpired(AppError):
    def __init__(self, message: str = "Procore authorization expired", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, status_code=401, code="PROCORE_AUTH_EXPIRED", details=details or {})


class ProcoreRateLimited(AppError):
    def __init__(
        self,
        message: str = "Procore rate limited",
        retry_after_seconds: Optional[int] = None,
        retry_after: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        d = dict(details or {})
        header = retry_after or (str(retry_after_seconds) if retry_after_seconds is not None else None)
        if retry_after_seconds is not None:
            d["retry_after_seconds"] = retry_after_seconds
        super().__init__(
            message=message,
            status_code=429,
            code="PROCORE_RATE_LIMITED",
            details=d,
            retry_after_seconds=retry_after_seconds,
            retry_after=header,
        )


class ExternalServiceError(AppError):
    def __init__(self, message: str = "Upstream service error", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, status_code=502, code="EXTERNAL_SERVICE_ERROR", details=details or {})


class ProcoreOAuthError(AppError):
    def __init__(self, message: str = "Procore OAuth error", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, status_code=400, code="PROCORE_OAUTH_ERROR", details=details or {})


def app_error(
    status_code: int,
    message: str,
    *,
    code: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    retry_after_seconds: Optional[int] = None,
    retry_after: Optional[str] = None,
) -> AppError:
    """Build a typed error. 5xx messages are replaced with a generic client message."""
    resolved_code = code or STATUS_CODES.get(
        status_code,
        "INTERNAL_ERROR" if status_code >= 500 else "BAD_REQUEST",
    )
    if resolved_code not in ERROR_REGISTRY:
        logger.error("unregistered_error_code", extra={"error_code": resolved_code})
    client_message = message
    if status_code >= 500:
        logger.error(
            "server_error",
            extra={
                "error_code": resolved_code,
                "status_code": status_code,
                "internal_message": message,
                "request_id": get_request_id(),
            },
        )
        client_message = GENERIC_5XX_MESSAGES.get(status_code, "Internal server error")
        details = None
    return AppError(
        message=client_message,
        status_code=status_code,
        code=resolved_code,
        details=details or {},
        retry_after_seconds=retry_after_seconds,
        retry_after=retry_after or (str(retry_after_seconds) if retry_after_seconds is not None else None),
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
    if status_code == 400 and message == "Idempotency-Key header is required":
        code = "IDEMPOTENCY_KEY_REQUIRED"
    elif status_code == 409 and "already in progress" in lowered:
        code = "REQUEST_IN_PROGRESS"
    elif status_code == 404 and "procore connection" in lowered:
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


def structured_job_error(exc: BaseException) -> str:
    """Persist a job failure as JSON with code, message, and details."""
    if isinstance(exc, AppError):
        payload = {"code": exc.code, "message": exc.message, "details": exc.details or {}}
    elif _is_timeout(exc):
        payload = {
            "code": "JOB_TIMEOUT",
            "message": "Job timed out",
            "details": {"error_class": exc.__class__.__name__},
        }
    else:
        code = getattr(exc, "code", None)
        message = getattr(exc, "message", None)
        if isinstance(code, str) and code and isinstance(message, str) and message:
            payload = {"code": code, "message": message, "details": {}}
        else:
            payload = {
                "code": "JOB_FAILED",
                "message": "Job failed",
                "details": {"error_class": exc.__class__.__name__},
            }
    return json.dumps(payload, separators=(",", ":"))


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
