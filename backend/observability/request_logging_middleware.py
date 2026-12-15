from __future__ import annotations

import json
import logging
import time
import uuid

from typing import Optional, Any, Awaitable, Callable, Dict, List

# NOTE: We intentionally avoid importing `starlette.types` here because some editors/linters
# can run against a different interpreter than `backend/venv` and fail to resolve Starlette.
# These aliases match the standard ASGI callable signatures used by Starlette/FastAPI.
Scope = Dict[str, Any]
Message = Dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

from .degraded import degraded_meta, degraded_reasons, reset_degraded
from .request_id import set_request_id, reset_request_id

logger = logging.getLogger("qcqa.request")


class RequestResponseLoggingMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Only process HTTP requests
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Ensure state exists
        scope_state = scope.setdefault("state", {})

        # Extract request info
        method = scope.get("method", "UNKNOWN")
        path = scope.get("path", "")

        # Get or generate request ID
        request_id = _get_header(scope, b"x-request-id") or str(uuid.uuid4())

        # Store request ID
        scope_state["request_id"] = request_id
        token = set_request_id(request_id)
        reset_degraded()

        # Start timer
        start = time.perf_counter()
        status_code: Optional[int] = None
        start_message: Optional[Message] = None
        body_chunks: List[bytes] = []

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, start_message

            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                start_message = message
                return

            if message["type"] == "http.response.body":
                body_chunks.append(message.get("body") or b"")
                if message.get("more_body"):
                    return

                body = b"".join(body_chunks)
                headers = list((start_message or {}).get("headers", []))
                headers = [(k, v) for k, v in headers if k.lower() not in (b"x-request-id", b"x-degraded")]
                headers.append((b"x-request-id", request_id.encode("utf-8")))

                reasons = degraded_reasons()
                meta = degraded_meta()
                if reasons:
                    codes = ",".join(
                        str(item.get("code") or "") for item in reasons if item.get("code")
                    )
                    if codes:
                        headers.append((b"x-degraded", codes.encode("utf-8")))

                if meta and body and status_code is not None and 200 <= status_code < 300:
                    body = _inject_degraded_meta(body, headers, meta)

                if start_message is not None:
                    start_message["headers"] = headers
                    await send(start_message)
                await send({"type": "http.response.body", "body": body, "more_body": False})
                return

            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)

            # Route returned without a body message (e.g. some streaming edge cases).
            if start_message is not None and not body_chunks:
                headers = list(start_message.get("headers", []))
                headers = [(k, v) for k, v in headers if k.lower() not in (b"x-request-id", b"x-degraded")]
                headers.append((b"x-request-id", request_id.encode("utf-8")))
                reasons = degraded_reasons()
                if reasons:
                    codes = ",".join(
                        str(item.get("code") or "") for item in reasons if item.get("code")
                    )
                    if codes:
                        headers.append((b"x-degraded", codes.encode("utf-8")))
                start_message["headers"] = headers
                await send(start_message)
                await send({"type": "http.response.body", "body": b"", "more_body": False})

        except Exception:
            logger.exception(
                "request_failed",
                extra={
                    "code": "INTERNAL_ERROR",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                },
            )
            raise

        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)

            logger.info(
                "request_complete",
                extra={
                    "code": "REQUEST_COMPLETE",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )

            reset_request_id(token)


def _inject_degraded_meta(body: bytes, headers: list[tuple[bytes, bytes]], meta: dict[str, Any]) -> bytes:
    """Attach ``meta.degraded`` / ``warnings`` to JSON object responses."""
    content_type = _header_value(headers, b"content-type") or ""
    if "json" not in content_type.lower():
        # Still try when content-type omitted but body looks like JSON.
        stripped = body.lstrip()
        if not stripped.startswith(b"{") and not stripped.startswith(b"["):
            return body
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return body

    if isinstance(data, dict):
        existing = data.get("meta")
        if isinstance(existing, dict):
            warnings = list(existing.get("warnings") or []) + list(meta.get("warnings") or [])
            data["meta"] = {**existing, "degraded": True, "warnings": warnings}
        else:
            data["meta"] = meta
    elif isinstance(data, list):
        # Keep list clients working; X-Degraded header still signals fallback.
        return body
    else:
        return body

    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _set_header(headers, b"content-length", str(len(encoded)).encode("ascii"))
    return encoded


def _header_value(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    for key, value in headers:
        if key.lower() == name:
            try:
                return value.decode("utf-8")
            except Exception:
                return None
    return None


def _set_header(headers: list[tuple[bytes, bytes]], name: bytes, value: bytes) -> None:
    lowered = name.lower()
    for index, (key, _old) in enumerate(headers):
        if key.lower() == lowered:
            headers[index] = (key, value)
            return
    headers.append((name, value))


def _get_header(scope: Scope, header_name: bytes) -> Optional[str]:
    """Extract header value from ASGI scope"""
    for k, v in scope.get("headers") or []:
        if k.lower() == header_name:
            try:
                return v.decode("utf-8")
            except Exception:
                logger.warning(
                    "request_id_header_decode_failed",
                    extra={"code": "REQUEST_ID_HEADER_INVALID", "error_code": "REQUEST_ID_HEADER_INVALID"},
                )
                return None
    return None
