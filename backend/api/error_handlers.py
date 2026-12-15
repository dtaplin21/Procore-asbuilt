import logging

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from errors import AppError
from observability.request_id import get_request_id as context_request_id

log = logging.getLogger("qcqa")

STATUS_TO_CODE = {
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


def get_request_id(request: Request) -> str | None:
    """Read the id stored by request logging middleware."""
    state_id = getattr(request.state, "request_id", None)
    if isinstance(state_id, str) and state_id:
        return state_id
    return context_request_id()


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    details: dict | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = get_request_id(request)
    body = {"error": {"code": code, "message": message, "request_id": request_id}}
    if details:
        body["error"]["details"] = details
    response_headers = dict(headers or {})
    if request_id and "x-request-id" not in {k.lower() for k in response_headers}:
        response_headers["X-Request-Id"] = request_id
    return JSONResponse(status_code=status, content=body, headers=response_headers)


def _upstream_url(exc: httpx.RequestError | httpx.HTTPStatusError) -> str:
    request = getattr(exc, "request", None)
    if request is None:
        return ""
    return str(request.url.copy_with(query=None))


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        if exc.status_code >= 500:
            level = logging.ERROR
        elif exc.status_code in (401, 403, 429):
            level = logging.WARNING
        else:
            level = logging.INFO
        log.log(
            level,
            "app_error",
            extra={
                "code": exc.code,
                "status": exc.status_code,
                "request_id": get_request_id(request),
                "internal_message": exc.message,
            },
            exc_info=exc.status_code >= 500,
        )
        message = exc.message if exc.status_code < 500 else exc.default_message
        return error_response(request, exc.status_code, exc.code, message, exc.details, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http_exc(request: Request, exc: StarletteHTTPException):
        # Safety net for framework / third-party raises and un-migrated routes.
        status = exc.status_code
        code = STATUS_TO_CODE.get(status, "HTTP_ERROR" if status < 500 else "INTERNAL_ERROR")
        if status >= 500:
            log.error(
                "http_exception_5xx",
                extra={"code": code, "status": status, "request_id": get_request_id(request)},
                exc_info=True,
            )
            return error_response(request, status, code, "Something went wrong.")
        level = logging.WARNING if status in (401, 403, 429) else logging.INFO
        log.log(level, "http_exception", extra={"code": code, "status": status, "request_id": get_request_id(request)})
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        details = None if isinstance(exc.detail, str) else {"detail": exc.detail}
        return error_response(request, status, code, message, details, getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        fields = [
            {"path": ".".join(str(p) for p in e["loc"]), "message": e["msg"], "type": e["type"]}
            for e in exc.errors()
        ]
        log.info(
            "validation_error",
            extra={"code": "VALIDATION_ERROR", "request_id": get_request_id(request)},
        )
        return error_response(request, 422, "VALIDATION_ERROR", "Some fields are invalid.", {"fields": fields})

    @app.exception_handler(httpx.RequestError)
    async def _upstream_unreachable(request: Request, exc: httpx.RequestError):
        log.warning(
            "upstream_unreachable",
            extra={"code": "UPSTREAM_UNREACHABLE", "url": _upstream_url(exc), "request_id": get_request_id(request)},
        )
        return error_response(request, 502, "UPSTREAM_UNREACHABLE", "An external service could not be reached.")

    @app.exception_handler(httpx.HTTPStatusError)
    async def _upstream_error(request: Request, exc: httpx.HTTPStatusError):
        upstream = exc.response.status_code
        log.warning(
            "upstream_error",
            extra={
                "code": "UPSTREAM_ERROR",
                "upstream_status": upstream,
                "url": _upstream_url(exc),
                "request_id": get_request_id(request),
            },
        )
        return error_response(
            request,
            502,
            "UPSTREAM_ERROR",
            "An external service returned an error.",
            {"upstream_status": upstream},
        )

    @app.exception_handler(SQLAlchemyError)
    async def _db(request: Request, exc: SQLAlchemyError):
        log.exception("db_error", extra={"code": "DB_ERROR", "request_id": get_request_id(request)})
        return error_response(request, 500, "DB_ERROR", "Something went wrong.")

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled_error", extra={"code": "INTERNAL_ERROR", "request_id": get_request_id(request)})
        return error_response(request, 500, "INTERNAL_ERROR", "Something went wrong.")
