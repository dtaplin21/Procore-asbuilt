"""Contract: every registered handler returns the shared error envelope."""

from __future__ import annotations

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from api.error_handlers import register_error_handlers
from errors import ProjectNotFound
from observability.request_logging_middleware import RequestResponseLoggingMiddleware

ENVELOPE_KEYS = {"code", "message", "request_id"}


def _client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestResponseLoggingMiddleware)
    register_error_handlers(app)

    @app.get("/app-error")
    def app_error():
        raise ProjectNotFound()

    @app.get("/app-error-500")
    def app_error_500():
        from errors import AppError

        raise AppError("database password leaked", status_code=500)

    @app.get("/http-exception")
    def http_exception():
        raise HTTPException(status_code=418, detail="I'm a teapot")

    @app.get("/http-exception-500")
    def http_exception_500():
        raise HTTPException(status_code=500, detail="stack trace with secrets")

    class Payload(BaseModel):
        name: str

    @app.post("/validation")
    def validation(body: Payload):
        return body

    @app.get("/httpx-request")
    def httpx_request():
        raise httpx.ConnectError(
            "offline",
            request=httpx.Request("GET", "https://api.example.com/oauth?token=secret"),
        )

    @app.get("/httpx-status")
    def httpx_status():
        request = httpx.Request("GET", "https://api.example.com/v1")
        response = httpx.Response(503, request=request)
        raise httpx.HTTPStatusError("upstream", request=request, response=response)

    @app.get("/db")
    def db():
        raise SQLAlchemyError("connection refused to host=prod password=secret")

    @app.get("/unhandled")
    def unhandled():
        raise RuntimeError("secret stack detail")

    return TestClient(app, raise_server_exceptions=False)


def _assert_envelope(response, *, status: int, code: str, message: str | None = None) -> dict:
    assert response.status_code == status
    body = response.json()
    assert set(body.keys()) == {"error"}
    error = body["error"]
    assert ENVELOPE_KEYS <= set(error.keys())
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["request_id"], str) and error["request_id"]
    assert response.headers.get("x-request-id") == error["request_id"]
    if message is not None:
        assert error["message"] == message
    if status >= 500:
        # Generic client-facing copy; never leak handler internals.
        assert "secret" not in error["message"].lower()
        assert "password" not in error["message"].lower()
        assert "stack" not in error["message"].lower()
    return error


def test_app_error_envelope():
    response = _client().get("/app-error")
    _assert_envelope(
        response,
        status=404,
        code="PROJECT_NOT_FOUND",
        message="Project not found.",
    )


def test_app_error_5xx_is_generic():
    response = _client().get("/app-error-500")
    _assert_envelope(
        response,
        status=500,
        code="INTERNAL_ERROR",
        message="Something went wrong.",
    )
    assert "password" not in response.text


def test_http_exception_envelope():
    response = _client().get("/http-exception")
    _assert_envelope(
        response,
        status=418,
        code="HTTP_ERROR",
        message="I'm a teapot",
    )


def test_http_exception_5xx_is_generic():
    response = _client().get("/http-exception-500")
    _assert_envelope(
        response,
        status=500,
        code="INTERNAL_ERROR",
        message="Something went wrong.",
    )
    assert "stack" not in response.text


def test_validation_envelope():
    response = _client().post("/validation", json={})
    error = _assert_envelope(
        response,
        status=422,
        code="VALIDATION_ERROR",
        message="Some fields are invalid.",
    )
    fields = error["details"]["fields"]
    assert fields
    assert {"path", "message", "type"} <= set(fields[0])


def test_httpx_request_error_envelope():
    response = _client().get("/httpx-request")
    _assert_envelope(
        response,
        status=502,
        code="UPSTREAM_UNREACHABLE",
        message="An external service could not be reached.",
    )
    assert "token=secret" not in response.text


def test_httpx_status_error_envelope():
    error = _assert_envelope(
        _client().get("/httpx-status"),
        status=502,
        code="UPSTREAM_ERROR",
        message="An external service returned an error.",
    )
    assert error["details"]["upstream_status"] == 503


def test_sqlalchemy_error_envelope():
    response = _client().get("/db")
    _assert_envelope(
        response,
        status=500,
        code="DB_ERROR",
        message="Something went wrong.",
    )
    assert "password" not in response.text


def test_unhandled_exception_envelope():
    response = _client().get("/unhandled")
    _assert_envelope(
        response,
        status=500,
        code="INTERNAL_ERROR",
        message="Something went wrong.",
    )
    assert "secret" not in response.text
