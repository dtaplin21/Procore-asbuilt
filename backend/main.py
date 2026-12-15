from models.database import User, Company, ProcoreConnection, JobQueue
from models.schemas import UserCreate, UserResponse, JobCreate, JobResponse
from observability.request_logging_middleware import RequestResponseLoggingMiddleware
from fastapi import FastAPI, Request
from observability.logging_config import configure_logging
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.middleware.cors import CORSMiddleware

from api.procore_frame import ProcoreFrameAncestorsMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from errors import AppError, GENERIC_5XX_MESSAGES, app_error_from_http
from observability.request_id import get_request_id
from api.routes import (
    dashboard,
    projects,
    findings,
    submittals,
    rfis,
    inspections,
    objects,
    insights,
    procore,
    procore_auth,
    procore_inspection_links,
    procore_writeback,
    drawings,
    drawing_files,
    drawing_markups,
    evidence,
    evidence_records,
    drawing_alignment,
    drawing_regions,
    drawing_progress,
    inspection_reviews,
    testing_master_perception,
)
from database import init_db
from config import cors_allowed_origins, settings as app_settings
import os
import logging
import httpx
from sqlalchemy.exc import SQLAlchemyError

configure_logging()

tags_metadata = [
    {"name": "drawing-regions", "description": "Inspectable zones on master drawings (CRUD + inspection summary)."},
    {"name": "projects", "description": "Projects, drawings, and project-scoped resources."},
    {"name": "findings", "description": "Project findings with serialized API rows."},
    {"name": "insights", "description": "AI findings and insights."},
    {"name": "evidence", "description": "Document evidence (specs, inspection docs)."},
    {"name": "inspection-reviews", "description": "Human pass/fail reviews scoped to alignments or inspection runs (optional region)."},
    {"name": "drawing-progress", "description": "Per-master drawing progress snapshot."},
]

app = FastAPI(
    title="QC/QA AI Platform - Procore Integration",
    description="AI-powered Quality Control platform with Procore integration",
    version="1.0.0",
    openapi_tags=tags_metadata,
)

app.add_middleware(RequestResponseLoggingMiddleware)  # Add middleware

# ------------------------------------------------------------
# Error handling boundary (centralized exception handlers)
# ------------------------------------------------------------

logger = logging.getLogger("qcqa")


def _retry_after_value(retry_after: str | int | None) -> str | None:
    if retry_after is None:
        return None
    text = str(retry_after).strip()
    return text or None


def _error_response(status_code: int, error: dict, retry_after: str | int | None = None) -> JSONResponse:
    headers = {}
    header = _retry_after_value(retry_after)
    if header is not None and status_code in (429, 503):
        headers["Retry-After"] = header
    return JSONResponse(status_code=status_code, content={"error": error}, headers=headers)


def _client_error_payload(status_code: int, error: dict) -> dict:
    payload = dict(error)
    payload.setdefault("request_id", get_request_id() or "")
    if status_code >= 500:
        payload["message"] = GENERIC_5XX_MESSAGES.get(status_code, "Internal server error")
    return payload


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    if exc.status_code >= 500:
        logger.exception(
            "AppError",
            extra={
                "error_code": exc.code,
                "request_id": get_request_id(),
                "internal_message": exc.message,
            },
        )
    else:
        logger.warning("AppError", extra={"error_code": exc.code, "request_id": get_request_id()})
    return _error_response(
        exc.status_code,
        _client_error_payload(exc.status_code, exc.to_response()),
        exc.retry_after or exc.retry_after_seconds,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    converted = app_error_from_http(exc.status_code, exc.detail)
    logger.warning(
        "HTTPException converted",
        extra={"error_code": converted.code, "request_id": get_request_id()},
    )
    headers = dict(exc.headers or {})
    response = _error_response(
        converted.status_code,
        _client_error_payload(converted.status_code, converted.to_response()),
        converted.retry_after or converted.retry_after_seconds,
    )
    for key, value in headers.items():
        response.headers[key] = value
    return response


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(request: Request, exc: RequestValidationError):
    fields = []
    for item in exc.errors():
        loc = item.get("loc") or ()
        fields.append(
            {
                "path": ".".join(str(part) for part in loc),
                "message": item.get("msg") or "Invalid value",
                "type": item.get("type") or "value_error",
            }
        )
    return _error_response(
        422,
        {
            "code": "VALIDATION_ERROR",
            "message": "Request validation failed",
            "details": {"fields": fields},
            "request_id": get_request_id() or "",
        },
    )


@app.exception_handler(httpx.RequestError)
async def httpx_request_error_handler(request: Request, exc: httpx.RequestError):
    logger.exception("Upstream request failed", extra={"url": str(getattr(exc.request, "url", "")), "request_id": get_request_id()})
    return _error_response(
        502,
        _client_error_payload(
            502,
            {
                "code": "UPSTREAM_UNREACHABLE",
                "message": "Failed to reach upstream service",
                "request_id": get_request_id() or "",
            },
        ),
    )


@app.exception_handler(httpx.HTTPStatusError)
async def httpx_status_error_handler(request: Request, exc: httpx.HTTPStatusError):
    # Procore (or other upstream) returned a non-2xx response.
    status = exc.response.status_code if exc.response is not None else 502
    logger.exception("Upstream returned error status", extra={"status": status, "url": str(exc.request.url), "request_id": get_request_id()})
    retry_after = None
    if exc.response is not None:
        retry_after = exc.response.headers.get("Retry-After")
    response_status = 429 if status == 429 else 502
    return _error_response(
        response_status,
        _client_error_payload(
            response_status,
            {
                "code": "PROCORE_RATE_LIMITED" if status == 429 else "UPSTREAM_ERROR",
                "message": "Procore rate limited" if status == 429 else "Upstream service returned an error",
                "details": {"upstream_status": status},
                "request_id": get_request_id() or "",
            },
        ),
        retry_after,
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError):
    logger.exception("Database error", extra={"request_id": get_request_id()})
    return _error_response(
        500,
        _client_error_payload(
            500,
            {
                "code": "DB_ERROR",
                "message": "Internal server error",
                "request_id": get_request_id() or "",
            },
        ),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled exception", extra={"request_id": get_request_id()})
    return _error_response(
        500,
        {
            "code": "INTERNAL_ERROR",
            "message": "Internal server error",
            "request_id": get_request_id() or "",
        },
    )

# CORS: local dev defaults unless CORS_ALLOW_ORIGINS is set (production); see config.cors_allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-Id", "X-Degraded", "Retry-After"],
)
# Outermost: Procore may frame the app. Do not add X-Frame-Options.
app.add_middleware(ProcoreFrameAncestorsMiddleware)

# Include routers
app.include_router(dashboard.router)
app.include_router(projects.router)
app.include_router(findings.router)
app.include_router(submittals.router)
app.include_router(rfis.router)
app.include_router(inspections.router)
app.include_router(inspections.match_router)
app.include_router(objects.router)
app.include_router(insights.router)
app.include_router(procore.router)
app.include_router(procore_auth.router)
app.include_router(procore_inspection_links.router)
app.include_router(procore_writeback.router)
app.include_router(drawings.router)
app.include_router(drawing_files.router)
app.include_router(drawing_markups.router)
app.include_router(evidence.router)
app.include_router(evidence_records.router)
app.include_router(drawing_regions.router)
app.include_router(drawing_progress.router)
app.include_router(inspection_reviews.router)
app.include_router(testing_master_perception.router)

# Serve static files in production (if needed)
# static_dir = os.path.join(os.path.dirname(__file__), "..", "dist", "public")
# if os.path.exists(static_dir):
#     app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

@app.on_event("startup")
async def startup_event():
    """Initialize database on startup"""
    init_db()
    from ai.pipelines.ocr_engine import tesseract_is_available
    from config import document_ai_configured

    logger.info(
        "startup_complete",
        extra={
            "openai_configured": bool(app_settings.openai_api_key and app_settings.openai_api_key.strip()),
            "openai_chat_model": app_settings.openai_chat_model,
            "openai_vision_model": app_settings.openai_vision_model,
            "ocr_backend": app_settings.ocr_backend,
            "tesseract_available": tesseract_is_available(),
            "document_ai_enabled": app_settings.document_ai_enabled,
            "document_ai_evidence_enabled": app_settings.document_ai_evidence_enabled,
            "document_ai_configured": document_ai_configured(app_settings),
        },
    )

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    from ai.pipelines.ocr_engine import tesseract_is_available
    from config import document_ai_configured

    return {
        "status": "ok",
        "service": "qc-qa-platform",
        "openai_configured": bool(
            app_settings.openai_api_key and str(app_settings.openai_api_key).strip()
        ),
        "openai_chat_model": app_settings.openai_chat_model,
        "openai_vision_model": app_settings.openai_vision_model,
        "ocr_backend": app_settings.ocr_backend,
        "tesseract_available": tesseract_is_available(),
        "document_ai_enabled": app_settings.document_ai_enabled,
        "document_ai_evidence_enabled": app_settings.document_ai_evidence_enabled,
        "document_ai_configured": document_ai_configured(app_settings),
    }

@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "message": "QC/QA AI Platform API",
        "version": "1.0.0",
        "docs": "/docs"
    }

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "2000"))
    uvicorn.run(app, host="0.0.0.0", port=port, reload=True)

