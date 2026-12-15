import json
import logging

from observability.degraded import mark_degraded, reset_degraded
from observability.logging_config import JsonFormatter, QueryRedactionFilter, RequestIdFilter
from observability.request_id import set_request_id
from observability.side_effects import log_side_effect_failed


def _record(message: str, **extra) -> logging.LogRecord:
    record = logging.LogRecord("qcqa", logging.WARNING, __file__, 1, message, (), None)
    for key, value in extra.items():
        setattr(record, key, value)
    RequestIdFilter().filter(record)
    return record


def test_json_log_always_carries_request_id_and_code():
    token = set_request_id("req-log-1")
    try:
        payload = json.loads(JsonFormatter().format(_record("request_complete", code="REQUEST_COMPLETE")))
    finally:
        from observability.request_id import reset_request_id

        reset_request_id(token)
    assert payload["request_id"] == "req-log-1"
    assert payload["code"] == "REQUEST_COMPLETE"


def test_json_log_fills_missing_code():
    payload = json.loads(JsonFormatter().format(_record("request_complete")))
    assert payload["code"] == "request_complete"


def test_access_log_drops_oauth_query_values():
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1", "GET", "/api/procore/oauth/callback?code=secret-code&state=secret-state", "1.1", 307),
        None,
    )
    QueryRedactionFilter().filter(record)
    rendered = record.getMessage()
    assert "secret-code" not in rendered
    assert "secret-state" not in rendered
    assert "/api/procore/oauth/callback" in rendered


def test_ai_degraded_log_is_warning_without_traceback(caplog):
    reset_degraded()
    with caplog.at_level(logging.WARNING, logger="qcqa"):
        mark_degraded("AI_DEGRADED", "fallback")
    record = next(item for item in caplog.records if item.getMessage() == "ai_degraded")
    assert record.levelno == logging.WARNING
    assert record.code == "AI_DEGRADED"
    assert record.exc_info is None


def test_side_effect_log_is_warning_with_traceback(caplog):
    logger = logging.getLogger("qcqa.side")
    with caplog.at_level(logging.WARNING, logger="qcqa.side"):
        try:
            raise RuntimeError("enqueue failed")
        except RuntimeError:
            log_side_effect_failed(logger, "PROCORE_SYNC_ENQUEUE_FAILED")
    record = next(item for item in caplog.records if item.getMessage() == "side_effect_failed")
    assert record.levelno == logging.WARNING
    assert record.code == "PROCORE_SYNC_ENQUEUE_FAILED"
    assert record.exc_info is not None
