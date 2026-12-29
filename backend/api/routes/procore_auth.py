"""
Procore Authentication Routes
Handles OAuth flow and user authentication
"""
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from api.dependencies import get_db, get_idempotency_key
from api.security import procore_actor
from config import settings
from services.idempotency import (
    begin_idempotent_operation,
    finish_idempotent_operation,
    fail_idempotent_operation,
)
from services.procore_oauth import ProcoreOAuth
from services.procore_client import ProcoreAPIClient
from datetime import datetime
from typing import Optional, cast
import logging
import secrets

logger = logging.getLogger("qcqa")
from errors import (
    Conflict,
    ProcoreNotConnected,
    ProcoreOAuthError,
    ProcoreOAuthStateInvalid,
    ProcoreTokenRefreshConflict,
    Unauthenticated,
)
from observability.side_effects import log_side_effect_failed
from models.models import Company
from services.procore_connection_store import (
    get_active_connection,
    get_connection,
    set_active_company,
    upsert_connection,
    delete_connection,
)
from services.procore_sync_scheduler import try_enqueue_procore_inspection_sync

router = APIRouter(prefix="/api/procore", tags=["procore-auth"])


@router.get("/oauth/authorize")
async def authorize_procore(
    request: Request,
    db: Session = Depends(get_db)
):
    """Initiate Procore OAuth authorization flow for the signed-in application user."""
    from api.security import make_oauth_state

    user = getattr(request.state, "user", None) or {}
    uid = user.get("id") if isinstance(user, dict) else None
    if not isinstance(uid, int):
        raise Unauthenticated("Please sign in to this application.")

    oauth = ProcoreOAuth(db)
    state = make_oauth_state(uid)
    auth_url = oauth.get_authorization_url(state)
    return RedirectResponse(url=auth_url)

@router.get("/oauth/callback")
async def procore_oauth_callback(
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
    error: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Attach Procore tokens to the already signed-in application user."""
    from api.security import parse_oauth_state, scope_is_https, session_cookie_header
    from models.models import User
    from services.accounts import session_payload_for_user

    signed_in = getattr(request.state, "user", None) or {}
    uid = signed_in.get("id") if isinstance(signed_in, dict) else None
    if not isinstance(uid, int):
        raise Unauthenticated("Please sign in to this application.")

    state_uid = parse_oauth_state(state)
    if state_uid is None or state_uid != uid:
        raise ProcoreOAuthStateInvalid("Invalid state parameter")

    if error:
        raise ProcoreOAuthError(f"OAuth error: {error}")

    oauth = ProcoreOAuth(db)
    token_payload = await oauth.exchange_code_for_tokens(code)
    attached = await oauth.attach_tokens_to_user(token_payload, uid)

    procore_user_id = str(attached.get("procore_user_id", ""))

    active_conn = get_active_connection(db, procore_user_id)
    active_company_id = cast(int, active_conn.company_id) if active_conn else None

    if active_company_id is not None and procore_user_id:
        try_enqueue_procore_inspection_sync(
            db,
            company_id=active_company_id,
            procore_user_id=procore_user_id,
        )

    account = db.get(User, uid)
    if account is None:
        raise Unauthenticated("Please sign in to this application.")

    base = f"{settings.frontend_public_url.rstrip('/')}/settings"
    response = RedirectResponse(url=f"{base}?procore_connected=true")
    response.headers.append(
        "set-cookie",
        session_cookie_header(
            session_payload_for_user(account, procore_user_id=procore_user_id),
            secure=scope_is_https(request.scope),
        ),
    )
    return response


@router.get("/session")
async def procore_session(request: Request, db: Session = Depends(get_db)):
    """Who this device is signed in as. The screen calls this on every visit."""
    auth_session = getattr(request.state, "auth_session", None) or {}
    procore_user_id = auth_session.get("procore_user_id") if isinstance(auth_session, dict) else None
    if not procore_user_id:
        return {"connected": False, "procore_user_id": None, "active_company_id": None}
    conn = get_active_connection(db, str(procore_user_id))
    if conn is None:
        return {"connected": False, "procore_user_id": None, "active_company_id": None}
    return {
        "connected": True,
        "procore_user_id": str(procore_user_id),
        "active_company_id": int(conn.company_id),
    }


@router.post("/oauth/refresh")
async def refresh_procore_token(
    user_id: str = Depends(procore_actor),
    idempotency_key: str = Depends(get_idempotency_key),
    db: Session = Depends(get_db),
):
    """Refresh Procore access token for the user's ACTIVE company connection (DB-backed)."""
    scope = f"procore_auth:refresh:{user_id}"
    request_payload = {"user_id": user_id}

    idem_row, should_execute = begin_idempotent_operation(
        db,
        scope=scope,
        idempotency_key=idempotency_key,
        request_payload=request_payload,
        ttl_minutes=60,
    )

    if not should_execute:
        row_status = getattr(idem_row, "status", None)
        cached_resp = dict(getattr(idem_row, "response_payload", None) or {})
        if row_status == "completed":
            return cached_resp
        if row_status == "in_progress":
            raise ProcoreTokenRefreshConflict("Refresh already in progress")
        from services.idempotency import reject_failed_replay

        reject_failed_replay(row_status)

    try:
        oauth = ProcoreOAuth(db)
        new_payload = await oauth.refresh_token(user_id)
        response = {
            "success": True,
            "expires_at": new_payload["expires_at"].isoformat(),
        }
        finish_idempotent_operation(db, row_id=cast(int, idem_row.id), response_payload=response)
        return response
    except Exception as e:
        fail_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload={"success": False, "error": str(e)},
        )
        raise

@router.get("/status")
async def get_procore_status(
    user_id: str = Depends(procore_actor),
    db: Session = Depends(get_db),
):
    """Get Procore connection status for user (DB-backed)."""
    oauth = ProcoreOAuth(db)

    conn = get_active_connection(db, user_id)
    if not conn:
        return {
            "connected": False,
            "last_synced_at": None,
            "sync_status": "idle",
            "projects_linked": 0,
            "error_message": "Not connected to Procore",
            "procore_user_id": None,
            "active_company_id": None,
            "company_name": None,
        }

    # Check expiry using token_expires_at
    expires_at = cast(datetime, conn.token_expires_at)
    is_expired = datetime.utcnow() >= expires_at

    if is_expired:
        try:
            await oauth.refresh_token(user_id)  # refreshes + persists active row
            conn = get_active_connection(db, user_id)
        except Exception:
            log_side_effect_failed(
                logger,
                "PROCORE_TOKEN_REFRESH_FAILED",
                procore_user_id=str(user_id),
            )
            return {
                "connected": False,
                "last_synced_at": None,
                "sync_status": "error",
                "projects_linked": 0,
                "error_message": "Procore authorization expired. Reconnect your Procore account.",
                "procore_user_id": cast(str, conn.procore_user_id) if conn else None,
                "active_company_id": cast(int, conn.company_id) if conn else None,
                "company_name": None,
            }

    company = None
    if conn:
        company_id_val = cast(int, conn.company_id)
        company = db.query(Company).filter(Company.id == company_id_val).first()

    updated_at_val = cast(datetime, conn.updated_at) if conn else None
    sync_status = cast(Optional[str], getattr(conn, "sync_status", None)) or "idle"
    sync_error = cast(Optional[str], getattr(conn, "sync_error_message", None))
    return {
        "connected": True,
        "last_synced_at": updated_at_val.isoformat() if updated_at_val else None,
        "sync_status": sync_status,
        "projects_linked": 0,
        "error_message": sync_error if sync_status == "enqueue_failed" else None,
        "procore_user_id": cast(str, conn.procore_user_id) if conn else None,
        "active_company_id": cast(int, conn.company_id) if conn else None,
        "company_name": cast(str, company.name) if company else None,
    }

@router.get("/me")
async def get_current_user(
    user_id: str = Depends(procore_actor),
    db: Session = Depends(get_db)
):
    """Get current authenticated user info"""
    conn = get_active_connection(db, user_id)
    if not conn:
        raise ProcoreNotConnected(details={"user_id": user_id})
    
    async with ProcoreAPIClient(db, user_id) as client:
        user_info = await client.get_current_user()
        return user_info

@router.get("/companies")
async def get_companies(
    user_id: str = Depends(procore_actor),
    db: Session = Depends(get_db)
):
    """List all companies user has access to"""
    conn = get_active_connection(db, user_id)
    if not conn:
        raise ProcoreNotConnected(details={"user_id": user_id})
    
    async with ProcoreAPIClient(db, user_id) as client:
        companies = await client.get_companies()
        return companies


@router.get("/companies/local")
async def get_local_companies(
    user_id: str = Depends(procore_actor),
    db: Session = Depends(get_db),
):
    """
    Returns local Company rows (internal id) for the companies the user has access to.
    Uses ProcoreAPIClient to fetch /companies, then maps to DB Company records.
    """
    conn = get_active_connection(db, user_id)
    if not conn:
        raise ProcoreNotConnected(details={"user_id": user_id})

    async with ProcoreAPIClient(db, user_id) as client:
        procore_companies = await client.get_companies()

    procore_ids = [str(c.get("id")) for c in (procore_companies or []) if c.get("id") is not None]
    if not procore_ids:
        return []

    rows = db.query(Company).filter(Company.procore_company_id.in_(procore_ids)).all()

    return [
        {"id": r.id, "name": r.name, "procore_company_id": r.procore_company_id}
        for r in rows
    ]

@router.post("/company/select")
async def select_active_company(
    user_id: str = Depends(procore_actor),
    company_id: int = Query(...),
    idempotency_key: str = Depends(get_idempotency_key),
    db: Session = Depends(get_db),
):
    """
    Switch active Procore company context for this procore_user_id.
    Marks other connections inactive and activates this one.
    """
    scope = f"procore_auth:company_select:{user_id}:{company_id}"
    request_payload = {"user_id": user_id, "company_id": company_id}

    idem_row, should_execute = begin_idempotent_operation(
        db,
        scope=scope,
        idempotency_key=idempotency_key,
        request_payload=request_payload,
        ttl_minutes=60,
    )

    if not should_execute:
        row_status = getattr(idem_row, "status", None)
        cached_resp = dict(getattr(idem_row, "response_payload", None) or {})
        if row_status == "completed":
            return cached_resp
        if row_status == "in_progress":
            raise Conflict("Company select already in progress")
        from services.idempotency import reject_failed_replay

        reject_failed_replay(row_status)

    conn = get_connection(db, company_id, user_id)
    if not conn:
        fail_idempotent_operation(
            db,
            row_id=cast(int, idem_row.id),
            response_payload={"success": False, "error": "No Procore connection found for that company/user"},
        )
        raise ProcoreNotConnected("No Procore connection found for that company/user")

    set_active_company(db, user_id, company_id)
    db.commit()

    # Trigger Procore AI sync + RAG indexing for the newly selected company.
    # Enqueue failure must not fail company select.
    try_enqueue_procore_inspection_sync(
        db,
        company_id=int(company_id),
        procore_user_id=str(user_id),
    )

    response = {"success": True, "active_company_id": int(company_id)}
    finish_idempotent_operation(db, row_id=cast(int, idem_row.id), response_payload=response)
    return response

@router.get("/projects")
async def get_projects(
    user_id: str = Depends(procore_actor),
    company_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """List all projects user has access to"""
    conn = get_active_connection(db, user_id)
    if not conn:
        raise ProcoreNotConnected(details={"user_id": user_id})
    
    async with ProcoreAPIClient(db, user_id) as client:
        projects = await client.get_projects(company_id)
        return projects

@router.get("/projects/{project_id}")
async def get_project(
    project_id: str,
    user_id: str = Depends(procore_actor),
    company_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Get project details"""
    conn = get_active_connection(db, user_id)
    if not conn:
        raise ProcoreNotConnected(details={"user_id": user_id})
    
    async with ProcoreAPIClient(db, user_id) as client:
        project = await client.get_project(project_id, company_id)
        return project

@router.get("/projects/{project_id}/team")
async def get_project_team(
    project_id: str,
    user_id: str = Depends(procore_actor),
    company_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Get project team members"""
    conn = get_active_connection(db, user_id)
    if not conn:
        raise ProcoreNotConnected(details={"user_id": user_id})
    
    async with ProcoreAPIClient(db, user_id) as client:
        team = await client.get_project_users(project_id, company_id)
        return team

def _keep_app_session(body: dict, request: Request, db: Session) -> JSONResponse:
    """Disconnect Procore without clearing the application session cookie."""
    from api.security import scope_is_https, session_cookie_header
    from models.models import User
    from services.accounts import session_payload_for_user

    response = JSONResponse(body)
    signed_in = getattr(request.state, "user", None) or {}
    uid = signed_in.get("id") if isinstance(signed_in, dict) else None
    if isinstance(uid, int):
        account = db.get(User, uid)
        if account is not None:
            response.headers.append(
                "set-cookie",
                session_cookie_header(
                    session_payload_for_user(account),
                    secure=scope_is_https(request.scope),
                ),
            )
    return response


@router.post("/disconnect")
async def disconnect_procore(
    request: Request,
    user_id: str = Depends(procore_actor),
    company_id: Optional[int] = Query(None),
    idempotency_key: str = Depends(get_idempotency_key),
    db: Session = Depends(get_db),
):
    """
    Disconnect Procore.

    If company_id is provided: delete that specific (company_id, user_id) connection.
    If not provided: delete the ACTIVE connection.
    """
    scope_suffix = company_id if company_id is not None else "active"
    scope = f"procore_auth:disconnect:{user_id}:{scope_suffix}"
    request_payload = {"user_id": user_id, "company_id": company_id}

    idem_row, should_execute = begin_idempotent_operation(
        db,
        scope=scope,
        idempotency_key=idempotency_key,
        request_payload=request_payload,
        ttl_minutes=60,
    )

    if not should_execute:
        row_status = getattr(idem_row, "status", None)
        cached_resp = dict(getattr(idem_row, "response_payload", None) or {})
        if row_status == "completed":
            return _keep_app_session(cached_resp, request, db)
        if row_status == "in_progress":
            raise Conflict("Disconnect already in progress")
        from services.idempotency import reject_failed_replay

        reject_failed_replay(row_status)

    if company_id is None:
        active = get_active_connection(db, user_id)
        if not active:
            body = {"success": True, "message": "Disconnected from Procore"}
            finish_idempotent_operation(db, row_id=cast(int, idem_row.id), response_payload=body)
            return _keep_app_session(body, request, db)
        company_id = cast(int, active.company_id)

    delete_connection(db, user_id, company_id)

    response = {"success": True, "message": "Disconnected from Procore"}
    finish_idempotent_operation(db, row_id=cast(int, idem_row.id), response_payload=response)
    return _keep_app_session(response, request, db)

