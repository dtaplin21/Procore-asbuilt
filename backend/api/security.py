"""Signed session for this application, company membership, and the API gate.

``AUTH_REQUIRED`` is the switch for this application. When it is false, anyone
can read project data. When it is true, a missing session for this application
is rejected. Procore is a separate, optional connection and is never required
to view data. Development with the switch on and no cookie acts as the local user.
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

from fastapi import Query
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from config import settings

logger = logging.getLogger("qcqa.auth")

COOKIE_NAME = "qc_session"
# Kept until the person signs out. Browsers drop a cookie older than about 400 days.
SESSION_MAX_AGE = 400 * 24 * 60 * 60
OAUTH_STATE_MAX_AGE = 10 * 60

_PROJECT_PATH = re.compile(r"^/api/projects/(\d+)(?:/|$)")
_DRAWING_PATH = re.compile(r"^/api/drawings/(\d+)(?:/|$)")
_MARKUP_PATH = re.compile(r"^/api/markups/(\d+)(?:/|$)")
_INSPECTION_PATH = re.compile(r"^/api/inspections/([^/]+)(?:/|$)")
_DISCREPANCY_PATH = re.compile(r"^/api/discrepancies/(\d+)(?:/|$)")
_PROJECT_QUERY_PATHS = (
    "/api/objects",
    "/api/rfis",
    "/api/submittals",
    "/api/dashboard",
)

PUBLIC_PATHS = {
    "/",
    "/health",
    "/api/procore/oauth/authorize",
    "/api/procore/oauth/callback",
}
# Missing cookie returns "not signed in" instead of 401, so the screen can check quietly.
OPTIONAL_AUTH_PATHS = {
    "/api/procore/session",
}


def _signature(body: bytes) -> str:
    return hmac.new(settings.session_secret.encode(), body, hashlib.sha256).hexdigest()


def dump_session(payload: dict[str, Any]) -> str:
    body = json.dumps(
        {
            "uid": payload.get("uid"),
            "procore_user_id": payload.get("procore_user_id"),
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


def make_oauth_state() -> str:
    issued = str(int(time.time()))
    from secrets import token_urlsafe

    nonce = token_urlsafe(16)
    body = f"{issued}.{nonce}".encode()
    return f"{issued}.{nonce}.{_signature(body)}"


def oauth_state_is_valid(state: str) -> bool:
    parts = state.split(".")
    if len(parts) != 3:
        return False
    issued, nonce, sig = parts
    body = f"{issued}.{nonce}".encode()
    if not hmac.compare_digest(_signature(body), sig):
        return False
    try:
        age = int(time.time()) - int(issued)
    except ValueError:
        return False
    return 0 <= age <= OAUTH_STATE_MAX_AGE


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


def session_cookie_header(payload: dict[str, Any], *, secure: bool) -> str:
    token = dump_session(payload)
    pieces = [
        f"{COOKIE_NAME}={token}",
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


def _json_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message}},
    )


def _local_session(db) -> dict[str, Any] | None:
    from services.project_store import ensure_local_company, ensure_local_user_for_company

    company = ensure_local_company(db)
    user = ensure_local_user_for_company(db, int(company.id))
    db.commit()
    return {"uid": int(user.id)}


def _user_for_session(db, payload: dict[str, Any]):
    from models.models import User

    uid = payload.get("uid")
    if not isinstance(uid, int):
        return None
    return db.get(User, uid)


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


def require_company_membership(request: Request, db, company_id: int) -> None:
    """Reject a signed-in caller who is not a member of ``company_id``."""
    from errors import Forbidden

    if not settings.auth_required:
        return
    user = getattr(request.state, "user", None) or {}
    uid = user.get("id") if isinstance(user, dict) else None
    if not isinstance(uid, int) or not user_can_access_company(db, uid, company_id):
        raise Forbidden("You don't have access to this.")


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


class SessionAuthMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def _attach_existing_session(self, scope: Scope) -> None:
        """Remember a cookie when the gate is open. A missing cookie stays anonymous."""
        token = read_cookie(scope)
        if not token:
            return
        payload = load_session(token)
        if not payload:
            return
        from database import SessionLocal

        db = SessionLocal()
        try:
            user = _user_for_session(db, payload)
            if user is None:
                return
            state = scope.setdefault("state", {})
            state["user"] = {"id": int(user.id), "email": user.email}
            state["auth_session"] = payload
        finally:
            db.close()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if not settings.auth_required:
            await self._attach_existing_session(scope)
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        if path in PUBLIC_PATHS or path.startswith("/api/procore/oauth/"):
            await self.app(scope, receive, send)
            return

        from database import SessionLocal

        db = SessionLocal()
        set_cookie: str | None = None
        try:
            token = read_cookie(scope)
            payload = load_session(token) if token else None
            if payload is None and settings.app_env != "production":
                payload = _local_session(db)
                if payload is not None:
                    set_cookie = session_cookie_header(payload, secure=scope_is_https(scope))
            user = _user_for_session(db, payload) if payload else None
            if user is None and path not in OPTIONAL_AUTH_PATHS:
                response = _json_error(401, "UNAUTHENTICATED", "Please sign in to this application.")
                await response(scope, receive, send)
                return

            if user is not None:
                company_id = company_id_for_path(db, path, scope.get("query_string", b"").decode())
                if company_id is not None and not user_can_access_company(db, int(user.id), company_id):
                    response = _json_error(403, "FORBIDDEN", "You don't have access to this.")
                    await response(scope, receive, send)
                    return

                state = scope.setdefault("state", {})
                state["user"] = {"id": int(user.id), "email": user.email}
                state["auth_session"] = payload
                if path.endswith("/file") or "/pages/" in path:
                    logger.info(
                        "file_read",
                        extra={"path": path, "user_id": int(user.id)},
                    )
        finally:
            db.close()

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
