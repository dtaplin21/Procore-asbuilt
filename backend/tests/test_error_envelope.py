from fastapi.testclient import TestClient

from main import app


client = TestClient(app)


def test_missing_project_uses_error_envelope():
    response = client.get("/api/projects/999999")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "PROJECT_NOT_FOUND"
    assert body["error"]["message"] == "Project not found"
    assert body["error"]["request_id"]
    assert response.headers.get("x-request-id") == body["error"]["request_id"]


def test_validation_error_uses_field_details():
    response = client.post("/api/projects", json={})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["request_id"]
    fields = body["error"]["details"]["fields"]
    assert fields
    assert {"path", "message", "type"} <= set(fields[0])
