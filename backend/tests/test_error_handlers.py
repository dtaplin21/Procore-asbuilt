import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.error_handlers import _upstream_url, register_error_handlers
from errors import AIUnavailable, AppError, ProcoreRateLimited, ProjectNotFound
from observability.request_logging_middleware import RequestResponseLoggingMiddleware


def _client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestResponseLoggingMiddleware)
    register_error_handlers(app)

    @app.get("/project")
    def project():
        raise ProjectNotFound()

    @app.get("/secret")
    def secret():
        raise AppError("database password leaked", status_code=500)

    @app.get("/ai")
    def ai():
        raise AIUnavailable()

    @app.get("/rate")
    def rate():
        raise ProcoreRateLimited(retry_after="12")

    @app.get("/legacy")
    def legacy():
        raise HTTPException(status_code=418, detail="I'm a teapot")

    @app.get("/legacy-500")
    def legacy_500():
        raise HTTPException(status_code=500, detail="stack trace")

    return TestClient(app)


def test_project_not_found_uses_class_defaults():
    response = _client().get("/project")
    assert response.status_code == 404
    body = response.json()["error"]
    assert body["code"] == "PROJECT_NOT_FOUND"
    assert body["message"] == "Project not found."
    assert body["request_id"]


def test_server_app_error_hides_internal_message():
    response = _client().get("/secret")
    assert response.status_code == 500
    body = response.json()["error"]
    assert body["code"] == "INTERNAL_ERROR"
    assert body["message"] == "Something went wrong."
    assert "password" not in response.text


def test_ai_unavailable_uses_service_unavailable_status():
    response = _client().get("/ai")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AI_UNAVAILABLE"
    assert response.json()["error"]["message"] == "The AI service is unavailable. Try again shortly."


def test_procore_rate_limit_sets_retry_after():
    response = _client().get("/rate")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "PROCORE_RATE_LIMITED"
    assert response.headers.get("retry-after") == "12"


def test_http_exception_is_enveloped_before_routes_migrate():
    client = _client()
    teapot = client.get("/legacy")
    assert teapot.status_code == 418
    assert teapot.json()["error"]["code"] == "HTTP_ERROR"
    assert teapot.json()["error"]["message"] == "I'm a teapot"

    failed = client.get("/legacy-500")
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "INTERNAL_ERROR"
    assert failed.json()["error"]["message"] == "Something went wrong."
    assert "stack trace" not in failed.text


def test_upstream_log_url_strips_query_string():
    request = httpx.Request("GET", "https://api.procore.com/oauth/token?access_token=secret&code=abc")
    exc = httpx.ConnectError("offline", request=request)
    assert _upstream_url(exc) == "https://api.procore.com/oauth/token"
