"""AI / RAG degradation: wrappers, logging, and response meta."""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from errors import AIUnavailable, AppError
from observability.degraded import (
    degraded_meta,
    mark_degraded,
    reset_degraded,
    with_ai_fallback,
    with_ai_fallback_sync,
    with_ai_required,
    with_ai_required_sync,
)
from observability.request_logging_middleware import RequestResponseLoggingMiddleware


@pytest.fixture(autouse=True)
def _clear_degraded():
    reset_degraded()
    yield
    reset_degraded()


def test_with_ai_fallback_logs_and_uses_fallback(caplog):
    async def boom():
        raise httpx.ConnectError("unreachable")

    with caplog.at_level(logging.WARNING, logger="qcqa"):
        result = asyncio.run(
            with_ai_fallback(
                "discrepancy_notes",
                boom,
                lambda: "rule-based",
                model="gpt-4o-mini",
                message="AI notes unavailable; showing rule-based results.",
            )
        )

    assert result == "rule-based"
    record = next(item for item in caplog.records if item.getMessage() == "ai_degraded")
    assert record.feature == "discrepancy_notes"
    assert record.model == "gpt-4o-mini"
    assert record.error_type == "ConnectError"
    meta = degraded_meta()
    assert meta is not None
    assert meta["degraded"] is True
    assert meta["warnings"][0]["code"] == "AI_DEGRADED"
    assert meta["warnings"][0]["feature"] == "discrepancy_notes"


def test_with_ai_fallback_rethrows_app_errors():
    async def boom():
        raise AppError("nope", code="BAD", status_code=400)

    with pytest.raises(AppError):
        asyncio.run(with_ai_fallback("rag_embeddings", boom, lambda: None))


def test_with_ai_required_raises_ai_unavailable():
    async def boom():
        raise TimeoutError("slow")

    with pytest.raises(AIUnavailable) as exc_info:
        asyncio.run(with_ai_required("strict_feature", boom, model="gpt-4o-mini"))

    assert exc_info.value.code == "AI_UNAVAILABLE"
    assert exc_info.value.details["feature"] == "strict_feature"
    assert degraded_meta() is None


def test_with_ai_fallback_sync_and_required_sync():
    def boom():
        raise httpx.ReadTimeout("timeout")

    assert with_ai_fallback_sync("openai_vision", boom, lambda: "") == ""
    meta = degraded_meta()
    assert meta is not None
    assert meta["warnings"][0]["feature"] == "openai_vision"

    reset_degraded()
    with pytest.raises(AIUnavailable):
        with_ai_required_sync("openai_vision", boom, model="gpt-4o-mini")


def test_degradable_endpoint_injects_meta_and_header():
    app = FastAPI()
    app.add_middleware(RequestResponseLoggingMiddleware)

    @app.get("/ok")
    def ok():
        mark_degraded(
            "AI_DEGRADED",
            "AI notes unavailable; showing rule-based results.",
            feature="discrepancy_notes",
            model="gpt-4o-mini",
            error_type="ConnectError",
        )
        return {"items": [], "ok": True}

    client = TestClient(app)
    response = client.get("/ok")
    assert response.status_code == 200
    assert response.headers.get("x-degraded") == "AI_DEGRADED"
    body = response.json()
    assert body["ok"] is True
    assert body["meta"]["degraded"] is True
    assert body["meta"]["warnings"][0] == {
        "code": "AI_DEGRADED",
        "feature": "discrepancy_notes",
        "message": "AI notes unavailable; showing rule-based results.",
        "model": "gpt-4o-mini",
        "error_type": "ConnectError",
    }


def test_list_response_keeps_array_shape_but_sets_header():
    app = FastAPI()
    app.add_middleware(RequestResponseLoggingMiddleware)

    @app.get("/list")
    def listing():
        mark_degraded(
            "AI_DEGRADED",
            "Embedding search unavailable; using lexical ranking.",
            feature="rag_embeddings",
        )
        return [{"id": 1}]

    response = TestClient(app).get("/list")
    assert response.status_code == 200
    assert response.headers.get("x-degraded") == "AI_DEGRADED"
    assert response.json() == [{"id": 1}]


def test_openai_client_raise_returns_200_with_degraded_meta():
    """Force an OpenAI SDK failure through with_ai_fallback → 200 + meta.degraded."""
    import openai

    app = FastAPI()
    app.add_middleware(RequestResponseLoggingMiddleware)

    @app.get("/notes")
    def notes():
        def call_openai():
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com/v1"))

        text = with_ai_fallback_sync(
            "discrepancy_notes",
            call_openai,
            lambda: "rule-based notes",
            model="gpt-4o-mini",
            message="AI notes unavailable; showing rule-based results.",
        )
        return {"notes": text}

    response = TestClient(app).get("/notes")
    assert response.status_code == 200
    assert response.headers.get("x-degraded") == "AI_DEGRADED"
    body = response.json()
    assert body["notes"] == "rule-based notes"
    assert body["meta"]["degraded"] is True
    assert body["meta"]["warnings"][0]["code"] == "AI_DEGRADED"
    assert body["meta"]["warnings"][0]["feature"] == "discrepancy_notes"
