"""Signed session for this application, company membership, and the API gate.

``AUTH_REQUIRED`` is the switch for this application. When it is false, anyone
can read project data. When it is true, a missing session for this application
is rejected. Procore is a separate, optional connection and is never required
to view data.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from typing import Any
from urllib.parse import urlparse

from fastapi import Query
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from config import (
    cors_allowed_origins,
    local_request_origins,
    request_host_is_local,
    settings,
)

logger = logging.getLogger("qcqa.auth")

COOKIE_NAME = "qc_session"
# Kept until the person signs out. Browsers drop a cookie older than about 400 days.
SESSION_MAX_AGE = 400 * 24 * 60 * 60
SESSION_SLIDE_REMAINING = 30 * 24 * 60 * 60
OAUTH_STATE_MAX_AGE = 10 * 60
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_PROJECT_PATH = re.compile(r"^/api/projects/(\d+)(?:/|$)")
_DRAWING_PATH = re.compile(r"^/api/drawings/(\d+)(?:/|$)")
_MARKUP_PATH = re.compile(r"^/api/markups/(\d+)(?:/|$)")
_INSPECTION_PATH = re.compile(r"^/api/inspections/([^/]+)(?:/|$)")
_DISCREPANCY_PATH = re.compile(r"^/api/discrepancies/(\d+)(?:/|$)")
_OBJECT_ID_PATH = re.compile(r"^/api/objects/([^/]+)$")
_RFI_ID_PATH = re.compile(r"^/api/rfis/([^/]+)$")
_SUBMITTAL_ID_PATH = re.compile(r"^/api/submittals/([^/]+)$")
_PROJECT_QUERY_PATHS = (
    "/api/objects",
    "/api/rfis",
    "/api/submittals",
    "/api/dashboard",
)
_UNSCOPED_LIST_PATHS = {
    "/api/objects",
    "/api/rfis",
    "/api/submittals",
    "/api/dashboard/stats",
}

PUBLIC_PATHS = {
    "/health",
    "/api/auth/signup",
    "/api/auth/signin",
    "/api/auth/signout",
}
# Missing cookie returns a quiet probe instead of 401.
OPTIONAL_AUTH_PATHS = {
    "/api/auth/session",
}
CSRF_ALWAYS_PATHS = {
    "/api/auth/signup",
    "/api/auth/signin",
}


def _signature(body: bytes) -> str:
    return hmac.new(settings.session_secret.encode(), body, hashlib.sha256).hexdigest()


def dump_session(payload: dict[str, Any]) -> str:
    body = json.dumps(
        {
            "uid": payload.get("uid"),
            "procore_user_id": payload.get("procore_user_id"),
            "sv": int(payload.get("sv") or 1),
            "exp": int(time.time()) + SESSION_MAX_AGE,
        }
    ).encode()
    encoded = urlsafe_b64encode(body).decode().rstrip("=")
    return f"{encoded}.{_signature(body)}"


def load_session(token: str) -> dict[str, Any] | None:
    encoded, separator, signature = token.partition(".")
    if not separator or not encoded or not signature:
        return None
    try:
        body = urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        data = json.loads(body.decode())
    except (ValueError, UnicodeError, json.JSONDecodeError):
        return None
    if not hmac.compare_digest(_signature(body), signature):
        return None
    if not isinstance(data, dict) or int(data.get("exp") or 0) < int(time.time()):
        return None
    return data


def make_oauth_state(uid: int) -> str:
    issued = str(int(time.time()))
    from secrets import token_urlsafe

    nonce = token_urlsafe(16)
    body = f"{issued}.{nonce}.{int(uid)}".encode()
    return f"{issued}.{nonce}.{int(uid)}.{_signature(body)}"


def parse_oauth_state(state: str) -> int | None:
    parts = state.split(".")
    if len(parts) != 4:
        return None
    issued, nonce, uid_text, sig = parts
    body = f"{issued}.{nonce}.{uid_text}".encode()
    if not hmac.compare_digest(_signature(body), sig):
        return None
    try:
        age = int(time.time()) - int(issued)
        uid = int(uid_text)
    except ValueError:
        return None
    if not (0 <= age <= OAUTH_STATE_MAX_AGE):
        return None
    return uid


def oauth_state_is_valid(state: str) -> bool:
    return parse_oauth_state(state) is not None


def procore_actor(request: Request, user_id: str | None = Query(None)) -> str:
    return bound_procore_user_id(request, user_id)


def bound_procore_user_id(request: Request, user_id: str | None = None) -> str:
    """Procore calls use a linked Procore account. The application gate does not require one."""
    from errors import ProcoreNotConnected

    session = getattr(request.state, "auth_session", None) or {}
    bound = session.get("procore_user_id") if isinstance(session, dict) else None
    if bound:
        return str(bound)
    if user_id and not settings.auth_required:
        return str(user_id)
    raise ProcoreNotConnected(message="Connect Procore to use this Procore action.")


def scope_is_https(scope: Scope) -> bool:
    """Honor a proxy's https mark. A local http server must not set Secure."""
    for key, value in scope.get("headers") or []:
        if key.lower() == b"x-forwarded-proto":
            proto = value.decode("latin1").split(",")[0].strip().lower()
            return proto == "https"
    return scope.get("scheme") == "https"


def _cookie_suffix(*, secure: bool) -> list[str]:
    if secure:
        # None lets the embedded Procore page send the cookie on later API calls.
        return ["SameSite=None", "Secure"]
    return ["SameSite=Lax"]


def session_cookie_header(
    payload: dict[str, Any], *, secure: bool, token: str | None = None
) -> str:
    value = token or dump_session(payload)
    pieces = [
        f"{COOKIE_NAME}={value}",
        "HttpOnly",
        "Path=/",
        f"Max-Age={SESSION_MAX_AGE}",
        *_cookie_suffix(secure=secure),
    ]
    return "; ".join(pieces)


def clear_session_cookie_header(*, secure: bool) -> str:
    pieces = [
        f"{COOKIE_NAME}=",
        "HttpOnly",
        "Path=/",
        "Max-Age=0",
        *_cookie_suffix(secure=secure),
    ]
    return "; ".join(pieces)


def read_cookie(scope: Scope) -> str | None:
    raw = scope.get("headers") or []
    for key, value in raw:
        if key.lower() == b"cookie":
            text = value.decode("latin1")
            for part in text.split(";"):
                name, _, rest = part.strip().partition("=")
                if name == COOKIE_NAME and rest:
                    return rest
    return None


def read_bearer_token(scope: Scope) -> str | None:
    """Return a session token from ``Authorization: Bearer``, if present."""
    raw = _header_map(scope).get("authorization") or ""
    scheme, _, remainder = raw.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = remainder.strip()
    return token or None


def read_session_token(scope: Scope) -> str | None:
    """Cookie first, then Bearer. iPad WebViews often drop the cross-site cookie."""
    return read_cookie(scope) or read_bearer_token(scope)


def _header_map(scope: Scope) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in scope.get("headers") or []:
        headers[key.decode("latin1").lower()] = value.decode("latin1")
    return headers


def request_origin(scope: Scope) -> str | None:
    headers = _header_map(scope)
    origin = (headers.get("origin") or "").strip().rstrip("/")
    if origin:
        return origin
    referer = (headers.get("referer") or "").strip()
    if not referer:
        return None
    parsed = urlparse(referer)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def origin_is_allowed(scope: Scope) -> bool:
    origin = request_origin(scope)
    if not origin:
        return False
    allowed = {item.rstrip("/") for item in cors_allowed_origins()}
    if origin in allowed:
        return True
    host = _header_map(scope).get("host") or ""
    if request_host_is_local(host) and origin in {
        item.rstrip("/") for item in local_request_origins()
    }:
        return True
    return False


def csrf_required(scope: Scope, path: str) -> bool:
    method = (scope.get("method") or "GET").upper()
    if method not in MUTATING_METHODS:
        return False
    if path in CSRF_ALWAYS_PATHS:
        return True
    return read_cookie(scope) is not None


def _json_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message}},
    )


def session_matches_user(user, payload: dict[str, Any]) -> bool:
    cookie_sv = payload.get("sv")
    if not isinstance(cookie_sv, int):
        return False
    user_sv = int(getattr(user, "session_version", 1) or 1)
    return cookie_sv == user_sv


def _user_for_session(db, payload: dict[str, Any]):
    from models.models import User

    uid = payload.get("uid")
    if not isinstance(uid, int):
        return None
    user = db.get(User, uid)
    if user is None or not session_matches_user(user, payload):
        return None
    if not getattr(user, "password_hash", None):
        return None
    return user


def company_ids_for_user(db, user_id: int) -> list[int]:
    from models.models import UserCompany

    rows = db.query(UserCompany.company_id).filter(UserCompany.user_id == user_id).all()
    return [int(row[0]) for row in rows]


def user_can_access_company(db, user_id: int, company_id: int) -> bool:
    from models.models import UserCompany

    row = (
        db.query(UserCompany)
        .filter(UserCompany.user_id == user_id, UserCompany.company_id == company_id)
        .first()
    )
    return row is not None


def role_for_user_company(db, user_id: int, company_id: int) -> str | None:
    from models.models import UserCompany

    row = (
        db.query(UserCompany)
        .filter(UserCompany.user_id == user_id, UserCompany.company_id == company_id)
        .first()
    )
    if row is None:
        return None
    role = (row.role or "").strip().lower()
    if role not in ("admin", "member"):
        return None
    return role


def require_company_membership(request: Request, db, company_id: int) -> None:
    """Reject a signed-in caller who is not a member of ``company_id``."""
    from errors import Forbidden

    if not settings.auth_required:
        return
    user = getattr(request.state, "user", None) or {}
    uid = user.get("id") if isinstance(user, dict) else None
    if not isinstance(uid, int) or not user_can_access_company(db, uid, company_id):
        raise Forbidden("You don't have access to this.")


def require_company_role(request: Request, db, company_id: int, allowed: set[str]) -> None:
    """Reject a signed-in caller whose company role is missing or not allowed."""
    from errors import Forbidden

    if not settings.auth_required:
        return
    user = getattr(request.state, "user", None) or {}
    uid = user.get("id") if isinstance(user, dict) else None
    if not isinstance(uid, int):
        raise Forbidden("You don't have access to this.")
    role = role_for_user_company(db, uid, company_id)
    if role not in allowed:
        raise Forbidden("You don't have access to this.")


def _project_company_id(db, project_id: int) -> int | None:
    from models.models import Project

    project = db.get(Project, project_id)
    if project is None:
        return None
    return int(project.company_id)


def _company_for_drawing(db, drawing_id: int) -> int | None:
    from models.models import Drawing

    drawing = db.get(Drawing, drawing_id)
    if drawing is None:
        return None
    return _project_company_id(db, int(drawing.project_id))


def _company_for_markup(db, markup_id: int) -> int | None:
    from models.drawing_markup import DrawingMarkup

    markup = db.get(DrawingMarkup, markup_id)
    if markup is None or markup.deleted_at is not None:
        return None
    return _company_for_drawing(db, int(markup.drawing_id))


def _company_for_evidence_key(db, evidence_key: str) -> int | None:
    from models.models import EvidenceRecord

    if not evidence_key.isdigit():
        return None
    evidence = db.get(EvidenceRecord, int(evidence_key))
    if evidence is None:
        return None
    return _project_company_id(db, int(evidence.project_id))


def _query_int(query: str, key: str) -> int | None:
    from urllib.parse import parse_qs

    values = parse_qs(query).get(key) or []
    if values and str(values[0]).isdigit():
        return int(values[0])
    return None


def _company_for_discrepancy(db, discrepancy_id: int) -> int | None:
    from models.inspection_discrepancy import InspectionDiscrepancy

    row = db.get(InspectionDiscrepancy, discrepancy_id)
    if row is None:
        return None
    return int(row.company_id)


def company_id_for_path(db, path: str, query: str) -> int | None:
    """Company that owns the resource, or None when the path is not tenant-scoped."""
    match = _PROJECT_PATH.match(path)
    if match:
        return _project_company_id(db, int(match.group(1)))
    match = _DRAWING_PATH.match(path)
    if match:
        return _company_for_drawing(db, int(match.group(1)))
    match = _MARKUP_PATH.match(path)
    if match:
        return _company_for_markup(db, int(match.group(1)))
    match = _INSPECTION_PATH.match(path)
    if match:
        return _company_for_evidence_key(db, match.group(1))
    match = _DISCREPANCY_PATH.match(path)
    if match:
        return _company_for_discrepancy(db, int(match.group(1)))
    if path == "/api/insights" or path.startswith("/api/insights/"):
        project_id = _query_int(query, "project_id")
        if project_id is not None:
            return _project_company_id(db, project_id)
    if path.startswith("/api/procore/inspection-sync"):
        company_id = _query_int(query, "company_id")
        if company_id is not None:
            return company_id
        project_id = _query_int(query, "project_id")
        if project_id is not None:
            return _project_company_id(db, project_id)
    if any(path == prefix or path.startswith(prefix + "/") for prefix in _PROJECT_QUERY_PATHS):
        project_id = _query_int(query, "project_id")
        if project_id is not None:
            return _project_company_id(db, project_id)
    return None


def unmapped_tenant_denial(path: str, query: str) -> tuple[int, str, str] | None:
    """Close placeholder catalog holes that cannot be mapped to a company."""
    if not settings.auth_required:
        return None
    if path in _UNSCOPED_LIST_PATHS and _query_int(query, "project_id") is None:
        return (403, "FORBIDDEN", "You don't have access to this.")
    if (
        _OBJECT_ID_PATH.match(path)
        or _RFI_ID_PATH.match(path)
        or _SUBMITTAL_ID_PATH.match(path)
    ):
        return (404, "NOT_FOUND", "Not found.")
    return None


def _is_image_request(path: str) -> bool:
    return path.endswith("/file") or "/pages/" in path


def _should_slide_session(payload: dict[str, Any], path: str) -> bool:
    if _is_image_request(path):
        return False
    remaining = int(payload.get("exp") or 0) - int(time.time())
    return remaining < SESSION_SLIDE_REMAINING


class SessionAuthMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def _send_with_cookie(
        self, scope: Scope, receive: Receive, send: Send, set_cookie: str | None
    ) -> None:
        if set_cookie is None:
            await self.app(scope, receive, send)
            return

        async def send_with_cookie(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.append((b"set-cookie", set_cookie.encode("latin1")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_cookie)

    async def _attach_existing_session(self, scope: Scope) -> str | None:
        """Remember a cookie when the gate is open. A missing cookie stays anonymous."""
        token = read_session_token(scope)
        if not token:
            return None
        payload = load_session(token)
        if not payload:
            return None
        from database import SessionLocal

        db = SessionLocal()
        try:
            user = _user_for_session(db, payload)
            if user is None:
                return None
            state = scope.setdefault("state", {})
            state["user"] = {"id": int(user.id), "email": user.email}
            state["auth_session"] = payload
            path = scope.get("path") or ""
            if _should_slide_session(payload, path):
                from services.accounts import session_payload_for_user

                refreshed = session_payload_for_user(
                    user, procore_user_id=payload.get("procore_user_id")
                )
                return session_cookie_header(refreshed, secure=scope_is_https(scope))
            return None
        finally:
            db.close()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        query = scope.get("query_string", b"").decode()

        if csrf_required(scope, path) and not origin_is_allowed(scope):
            response = _json_error(403, "FORBIDDEN", "This request origin is not allowed.")
            await response(scope, receive, send)
            return

        if not settings.auth_required:
            set_cookie = await self._attach_existing_session(scope)
            await self._send_with_cookie(scope, receive, send, set_cookie)
            return

        if path in PUBLIC_PATHS:
            await self.app(scope, receive, send)
            return

        from database import SessionLocal

        db = SessionLocal()
        set_cookie: str | None = None
        try:
            token = read_session_token(scope)
            payload = load_session(token) if token else None
            user = _user_for_session(db, payload) if payload else None
            if user is None and path not in OPTIONAL_AUTH_PATHS:
                response = _json_error(401, "UNAUTHENTICATED", "Please sign in to this application.")
                await response(scope, receive, send)
                return

            if user is not None:
                denial = unmapped_tenant_denial(path, query)
                if denial is not None:
                    status, code, message = denial
                    response = _json_error(status, code, message)
                    await response(scope, receive, send)
                    return

                company_id = company_id_for_path(db, path, query)
                if company_id is not None and not user_can_access_company(db, int(user.id), company_id):
                    response = _json_error(403, "FORBIDDEN", "You don't have access to this.")
                    await response(scope, receive, send)
                    return

                state = scope.setdefault("state", {})
                state["user"] = {"id": int(user.id), "email": user.email}
                state["auth_session"] = payload
                if _is_image_request(path):
                    logger.info(
                        "file_read",
                        extra={"path": path, "user_id": int(user.id)},
                    )
                elif payload is not None and _should_slide_session(payload, path):
                    from services.accounts import session_payload_for_user

                    refreshed = session_payload_for_user(
                        user, procore_user_id=payload.get("procore_user_id")
                    )
                    set_cookie = session_cookie_header(
                        refreshed, secure=scope_is_https(scope)
                    )
        finally:
            db.close()

        await self._send_with_cookie(scope, receive, send, set_cookie)
