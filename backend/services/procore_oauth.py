"""
Procore OAuth 2.0 Handler
Manages OAuth flow, token exchange/refresh, and DB persistence via procore_connections
"""
import httpx
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from config import procore_api_base_url, procore_authorization_url, procore_token_url, settings
from typing import Dict, Any, Optional, cast
import secrets
from errors import (
    ExternalServiceError,
    ProcoreAuthExpired,
    ProcoreNotConnected,
    ProcoreOAuthError,
    ProcoreRateLimited,
    ProcoreTokenRefreshConflict,
)
from services.procore_client import raise_for_procore_status

from models.models import Company
from services.procore_connection_store import get_active_connection, upsert_connection

class ProcoreOAuth:
    """Handles Procore OAuth 2.0 authentication flow"""
    
    def __init__(self, db: Session):
        self.db = db
        self.client_id = settings.procore_client_id
        self.client_secret = settings.procore_client_secret
        self.redirect_uri = settings.procore_redirect_uri
        self.authorization_url = procore_authorization_url()
        self.token_url = procore_token_url()
    
    def generate_state(self) -> str:
        """Generate secure state parameter for OAuth flow"""
        return secrets.token_urlsafe(32)
    
    def get_authorization_url(self, state: str) -> str:
        """Generate Procore OAuth authorization URL"""
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "state": state,
            # keep this scope string here (Procore expects space-delimited scopes)
            "scope": "read write",
        }
        
        query_string = "&".join([f"{k}={v}" for k, v in params.items()])
        return f"{self.authorization_url}?{query_string}"
    
    async def exchange_code_for_tokens(self, code: str) -> Dict[str, Any]:
        """
        Exchange authorization code for access + refresh token payload.

        IMPORTANT: This does not store tokens. The OAuth callback persists after /me and /companies.
        """
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    self.token_url,
                    data={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "redirect_uri": self.redirect_uri,
                        "grant_type": "authorization_code",
                        "code": code,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )

                if response.status_code >= 400:
                    status = response.status_code
                    details = {"upstream": "procore_oauth", "upstream_status": status}
                    if status == 429:
                        retry_after = (response.headers.get("retry-after") or "").strip() or None
                        raise ProcoreRateLimited(
                            headers={"Retry-After": retry_after} if retry_after else None,
                            retry_after=retry_after,
                            details=details,
                        )
                    if status in (400, 401, 403):
                        raise ProcoreOAuthError(details=details)
                    raise ExternalServiceError(message="Procore OAuth token exchange failed", details=details)
                token_data = response.json()
        except httpx.RequestError as e:
            raise ExternalServiceError(message="Failed to reach Procore OAuth", details={"upstream": "procore_oauth"}) from e
        
        # Calculate expiration time
        expires_in = token_data.get("expires_in", 3600)  # Default 1 hour
        expires_at = datetime.utcnow() + timedelta(seconds=expires_in)
        return {
            "access_token": token_data["access_token"],
            "refresh_token": token_data["refresh_token"],
            "expires_at": expires_at,
            "token_type": token_data.get("token_type", "Bearer"),
            "scope": token_data.get("scope"),
        }
    
    def _lock_active_connection(self, procore_user_id: str):
        """One refresh at a time for this user. Others wait, then reuse the new token."""
        from models.models import ProcoreConnection

        return (
            self.db.query(ProcoreConnection)
            .filter(
                ProcoreConnection.procore_user_id == str(procore_user_id),
                ProcoreConnection.is_active.is_(True),
                ProcoreConnection.revoked_at.is_(None),
            )
            .order_by(ProcoreConnection.updated_at.desc())
            .with_for_update()
            .first()
        )

    @staticmethod
    def _token_still_valid(expires_at: datetime | None) -> bool:
        if expires_at is None:
            return False
        expires = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)
        return expires > datetime.now(timezone.utc) + timedelta(seconds=60)

    @staticmethod
    def _connection_payload(conn) -> Dict[str, Any]:
        expires_at = conn.token_expires_at
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        from services.token_cipher import reveal_token

        return {
            "access_token": reveal_token(conn.access_token),
            "refresh_token": reveal_token(conn.refresh_token),
            "expires_at": expires_at,
            "token_type": conn.token_type or "Bearer",
            "scope": conn.scope,
        }

    async def refresh_token(self, procore_user_id: str) -> Dict[str, Any]:
        """
        Refresh the ACTIVE connection for this procore_user_id and persist updates to DB.

        The connection row is locked for the refresh. A second caller waits, then
        returns the token the first caller stored instead of rotating it again.
        """
        conn = self._lock_active_connection(procore_user_id)
        if not conn:
            raise ProcoreNotConnected(details={"user_id": procore_user_id})

        if self._token_still_valid(conn.token_expires_at):
            payload = self._connection_payload(conn)
            self.db.rollback()
            return payload

        from services.token_cipher import reveal_token

        current_refresh = reveal_token(conn.refresh_token)
        company_id = cast(int, conn.company_id)
        current_token_type = conn.token_type or "Bearer"
        current_scope = conn.scope

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    self.token_url,
                    data={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "grant_type": "refresh_token",
                        "refresh_token": current_refresh,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )

                if response.status_code >= 400:
                    status = response.status_code
                    details = {"upstream": "procore_oauth", "upstream_status": status}
                    self.db.rollback()
                    latest = get_active_connection(self.db, procore_user_id)
                    if latest is not None and self._token_still_valid(latest.token_expires_at):
                        return self._connection_payload(latest)
                    if status in (400, 401) and (
                        latest is None or reveal_token(latest.refresh_token) != current_refresh
                    ):
                        raise ProcoreTokenRefreshConflict(details=details)
                    if status == 401:
                        raise ProcoreAuthExpired(details=details)
                    if status == 429:
                        retry_after = (response.headers.get("retry-after") or "").strip() or None
                        raise ProcoreRateLimited(
                            headers={"Retry-After": retry_after} if retry_after else None,
                            retry_after=retry_after,
                            details=details,
                        )
                    if status == 400:
                        raise ProcoreOAuthError(message="Procore refresh token invalid", details=details)
                    raise ExternalServiceError(message="Procore token refresh failed", details=details)
                token_data = response.json()
        except httpx.RequestError as e:
            self.db.rollback()
            raise ExternalServiceError(message="Failed to reach Procore OAuth", details={"upstream": "procore_oauth"}) from e

        expires_in = token_data.get("expires_in", 3600)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        new_payload = {
            "access_token": token_data["access_token"],
            "refresh_token": token_data.get("refresh_token", current_refresh),
            "expires_at": expires_at,
            "token_type": token_data.get("token_type", current_token_type),
            "scope": token_data.get("scope", current_scope),
        }

        upsert_connection(
            db=self.db,
            company_id=company_id,
            procore_user_id=str(procore_user_id),
            access_token=new_payload["access_token"],
            refresh_token=new_payload["refresh_token"],
            token_expires_at=new_payload["expires_at"],
            token_type=new_payload["token_type"],
            scope=new_payload["scope"],
            make_active=True,
        )

        return new_payload
    
    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """Get current user info from Procore"""
        api_base = procore_api_base_url()
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{api_base}/rest/v1.0/me",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                )
                raise_for_procore_status(response, endpoint="/me", method="GET")
                return response.json()
        except httpx.RequestError as e:
            raise ExternalServiceError(
                message="Failed to reach Procore",
                details={"upstream": "procore", "endpoint": "/me", "method": "GET"},
            ) from e
    
    async def sync_user_info(self, token_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Calls /me + /companies (and best-effort /projects for first company),
        then persists token payload to procore_connections (Approach B).
        """
        access_token = token_payload["access_token"]
        user_info = await self.get_user_info(access_token)
        procore_user_id = str(user_info["id"])
        api_base = procore_api_base_url()

        # Get companies user belongs to
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                companies_response = await client.get(
                    f"{api_base}/rest/v1.0/companies",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                )
                raise_for_procore_status(companies_response, endpoint="/companies", method="GET")
                companies = companies_response.json()

                company_ids = [str(c["id"]) for c in companies]

                project_ids = []
                if companies:
                    first_procore_company_id = str(companies[0]["id"])
                    projects_response = await client.get(
                        f"{api_base}/rest/v1.0/projects",
                        headers={
                            "Authorization": f"Bearer {access_token}",
                            "Procore-Company-Id": first_procore_company_id,
                            "Content-Type": "application/json",
                        },
                    )
                    if projects_response.status_code == 200:
                        projects = projects_response.json()
                        project_ids = [str(p["id"]) for p in projects]
        except httpx.RequestError as e:
            raise ExternalServiceError(
                message="Failed to reach Procore",
                details={"upstream": "procore", "endpoint": "/companies", "method": "GET"},
            ) from e

        # Upsert Company rows (keyed by Company.procore_company_id)
        internal_company_id: Optional[int] = None
        for c in companies:
            procore_company_id = str(c["id"])
            name = c.get("name") or f"Procore Company {procore_company_id}"

            row = (
                self.db.query(Company)
                .filter(Company.procore_company_id == procore_company_id)
                .first()
            )
            if not row:
                row = Company(name=name, procore_company_id=procore_company_id)
                self.db.add(row)
                self.db.flush()

            if internal_company_id is None:
                internal_company_id = cast(int, row.id)

        if internal_company_id is None:
            raise ProcoreOAuthError(message="No Procore companies found")

        from models.models import User, UserCompany

        email = (user_info.get("email") or f"procore-{procore_user_id}@users.procore").strip()
        account = self.db.query(User).filter(User.email == email).first()
        if account is None:
            account = User(email=email)
            self.db.add(account)
            self.db.flush()
        for company_row in (
            self.db.query(Company)
            .filter(Company.procore_company_id.in_(company_ids))
            .all()
        ):
            link = (
                self.db.query(UserCompany)
                .filter(
                    UserCompany.user_id == account.id,
                    UserCompany.company_id == company_row.id,
                )
                .first()
            )
            if link is None:
                self.db.add(
                    UserCompany(
                        user_id=account.id,
                        company_id=company_row.id,
                        role="member",
                    )
                )
        self.db.flush()

        # Persist token payload for default (first) company and set active context
        upsert_connection(
            db=self.db,
            company_id=internal_company_id,
            procore_user_id=procore_user_id,
            access_token=token_payload["access_token"],
            refresh_token=token_payload["refresh_token"],
            token_expires_at=token_payload["expires_at"],
            token_type=token_payload.get("token_type", "Bearer"),
            scope=token_payload.get("scope"),
            make_active=True,
        )

        return {
            "procore_user_id": procore_user_id,
            "internal_user_id": int(account.id),
            "email": user_info.get("email", ""),
            "name": user_info.get("name", ""),
            "company_ids": company_ids,
            "project_ids": project_ids,
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    async def attach_tokens_to_user(
        self, token_payload: Dict[str, Any], user_id: int
    ) -> Dict[str, Any]:
        """Persist Procore tokens for an already signed-in application user.

        Does not create or switch the application identity from the Procore email.
        """
        from models.models import User, UserCompany

        account = self.db.get(User, user_id)
        if account is None:
            raise ProcoreOAuthError(message="Sign in to this application before connecting Procore.")

        access_token = token_payload["access_token"]
        user_info = await self.get_user_info(access_token)
        procore_user_id = str(user_info["id"])
        api_base = procore_api_base_url()

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                companies_response = await client.get(
                    f"{api_base}/rest/v1.0/companies",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                )
                raise_for_procore_status(companies_response, endpoint="/companies", method="GET")
                companies = companies_response.json()
                company_ids = [str(c["id"]) for c in companies]
        except httpx.RequestError as e:
            raise ExternalServiceError(
                message="Failed to reach Procore",
                details={"upstream": "procore", "endpoint": "/companies", "method": "GET"},
            ) from e

        internal_company_id: Optional[int] = None
        for c in companies:
            procore_company_id = str(c["id"])
            name = c.get("name") or f"Procore Company {procore_company_id}"
            row = (
                self.db.query(Company)
                .filter(Company.procore_company_id == procore_company_id)
                .first()
            )
            if not row:
                row = Company(name=name, procore_company_id=procore_company_id)
                self.db.add(row)
                self.db.flush()
            if internal_company_id is None:
                internal_company_id = cast(int, row.id)

        if internal_company_id is None:
            raise ProcoreOAuthError(message="No Procore companies found")

        for company_row in (
            self.db.query(Company)
            .filter(Company.procore_company_id.in_(company_ids))
            .all()
        ):
            link = (
                self.db.query(UserCompany)
                .filter(
                    UserCompany.user_id == account.id,
                    UserCompany.company_id == company_row.id,
                )
                .first()
            )
            if link is None:
                self.db.add(
                    UserCompany(
                        user_id=account.id,
                        company_id=company_row.id,
                        role="member",
                    )
                )
        self.db.flush()

        upsert_connection(
            db=self.db,
            company_id=internal_company_id,
            procore_user_id=procore_user_id,
            access_token=token_payload["access_token"],
            refresh_token=token_payload["refresh_token"],
            token_expires_at=token_payload["expires_at"],
            token_type=token_payload.get("token_type", "Bearer"),
            scope=token_payload.get("scope"),
            make_active=True,
        )

        return {
            "procore_user_id": procore_user_id,
            "internal_user_id": int(account.id),
            "email": account.email,
            "procore_email": user_info.get("email", ""),
            "company_ids": company_ids,
        }

