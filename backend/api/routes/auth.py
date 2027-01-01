"""First-party signup, sign-in, sign-out, and session probe."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.requests import Request as StarletteRequest

from api.dependencies import get_db
from api.security import (
    clear_session_cookie_header,
    dump_session,
    scope_is_https,
    session_cookie_header,
)
from config import settings
from errors import RateLimited, Unauthenticated
from services.accounts import (
    SIGNIN_FAILED_MESSAGE,
    authenticate_user,
    companies_for_user,
    normalize_email,
    session_payload_for_user,
    signup_user,
)
from services.login_throttle import clear_failures, is_blocked, record_failure

router = APIRouter(prefix="/api/auth", tags=["auth"])


class AccountCredentials(BaseModel):
    email: str = Field(min_length=1)
    password: str = Field(min_length=1)


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _session_response(body: dict, request: Request, payload: dict) -> JSONResponse:
    token = dump_session(payload)
    response = JSONResponse({**body, "session_token": token})
    response.headers.append(
        "set-cookie",
        session_cookie_header(
            payload, secure=scope_is_https(request.scope), token=token
        ),
    )
    return response


@router.post("/signup")
def signup(payload: AccountCredentials, request: Request, db: Session = Depends(get_db)):
    user = signup_user(db, payload.email, payload.password)
    body = {
        "authenticated": True,
        "user": {"id": int(user.id), "email": user.email},
        "companies": companies_for_user(db, int(user.id)),
    }
    return _session_response(body, request, session_payload_for_user(user))


@router.post("/signin")
def signin(payload: AccountCredentials, request: Request, db: Session = Depends(get_db)):
    try:
        email_key = normalize_email(payload.email)
    except Exception:
        email_key = (payload.email or "").strip().lower()
    ip = _client_ip(request)
    if is_blocked(email_key, ip):
        raise RateLimited("Too many sign-in attempts. Try again later.")
    try:
        user = authenticate_user(db, payload.email, payload.password)
    except Unauthenticated:
        record_failure(email_key, ip)
        raise Unauthenticated(SIGNIN_FAILED_MESSAGE) from None
    clear_failures(email_key, ip)
    body = {
        "authenticated": True,
        "user": {"id": int(user.id), "email": user.email},
        "companies": companies_for_user(db, int(user.id)),
    }
    return _session_response(body, request, session_payload_for_user(user))


@router.post("/signout")
def signout(request: Request):
    response = JSONResponse({"authenticated": False})
    response.headers.append(
        "set-cookie",
        clear_session_cookie_header(secure=scope_is_https(request.scope)),
    )
    return response


@router.get("/session")
def session_probe(request: StarletteRequest, db: Session = Depends(get_db)):
    user_state = getattr(request.state, "user", None) or {}
    uid = user_state.get("id") if isinstance(user_state, dict) else None
    authenticated = isinstance(uid, int)
    user_body = None
    companies: list[dict] = []
    if authenticated:
        user_body = {"id": int(uid), "email": user_state.get("email")}
        companies = companies_for_user(db, int(uid))
    return {
        "auth_required": bool(settings.auth_required),
        "authenticated": authenticated,
        "user": user_body,
        "companies": companies,
    }
