"""
Procore API Client Service
Handles all HTTP requests to Procore API with authentication
"""
import httpx
from typing import Optional, Dict, Any, List, cast
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from errors import (
    ExternalServiceError,
    ProcoreAuthExpired,
    ProcoreNotConnected,
    ProcoreRateLimited,
)
from models.models import Company
from services.procore_connection_store import get_active_connection
from config import procore_api_base_url


def _retry_after_header(response: httpx.Response) -> str | None:
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    value = raw.strip()
    return value or None


def raise_for_procore_status(
    response: httpx.Response,
    *,
    endpoint: str,
    method: str,
) -> None:
    """Translate a Procore HTTP failure before it reaches the request boundary."""
    status = response.status_code
    if status < 400:
        return
    details = {
        "upstream": "procore",
        "endpoint": endpoint,
        "method": method,
        "upstream_status": status,
    }
    if status == 401:
        raise ProcoreAuthExpired(details=details)
    if status == 429:
        retry_after = _retry_after_header(response)
        headers = {"Retry-After": retry_after} if retry_after else None
        raise ProcoreRateLimited(headers=headers, retry_after=retry_after, details=details)
    raise ExternalServiceError(details=details)


class ProcoreAPIClient:
    """Main client for interacting with Procore REST API"""
    
    API_VERSION = "v1.0"
    
    def __init__(self, db: Session, user_id: str):
        self.db = db
        self.user_id = user_id
        self.base_url = procore_api_base_url()
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=30.0)
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def _get_access_token(self) -> str:
        """Get valid access token, refreshing if necessary"""
        from services.procore_oauth import ProcoreOAuth
        
        conn = get_active_connection(self.db, self.user_id)
        
        if not conn:
            raise ProcoreNotConnected(details={"user_id": self.user_id})
        
        # Check if token is expired or expires soon (within 5 minutes)
        expires_at = cast(datetime, conn.token_expires_at)
        if datetime.utcnow() >= expires_at - timedelta(minutes=5):
            # Refresh token
            oauth = ProcoreOAuth(self.db)
            new_payload = await oauth.refresh_token(self.user_id)
            return str(new_payload["access_token"])
        
        from services.token_cipher import reveal_token

        return reveal_token(cast(str, conn.access_token))
    
    async def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """Make authenticated request to Procore API"""
        access_token = await self._get_access_token()
        
        url = f"{self.base_url}/rest/{self.API_VERSION}/{endpoint.lstrip('/')}"

        request_headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

        company_header = self._get_company_id()
        if company_header:
            request_headers["Procore-Company-Id"] = company_header
        
        if headers:
            request_headers.update(headers)
        
        try:
            if not self._client:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    response = await client.request(
                        method=method,
                        url=url,
                        params=params,
                        json=json_data,
                        headers=request_headers,
                    )
            else:
                response = await self._client.request(
                    method=method,
                    url=url,
                    params=params,
                    json=json_data,
                    headers=request_headers,
                )

            raise_for_procore_status(response, endpoint=endpoint, method=method)
            return response.json()

        except httpx.RequestError as e:
            raise ExternalServiceError(
                message="Failed to reach Procore",
                details={"upstream": "procore", "endpoint": endpoint, "method": method},
            ) from e

    def _ensure_list(self, data: Any) -> List[Dict[str, Any]]:
        """Normalize API response to list; handles raw array or {data|results|companies} wrapper."""
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("data", "results", "companies", "projects", "users", "submittals", "attachments", "rfis", "drawings", "inspections"):
                if key in data and isinstance(data[key], list):
                    return data[key]
        return []

    def _get_company_id(self) -> str:
        """
        Get Procore company id header value for the ACTIVE connection.

        NOTE: ProcoreConnection.company_id is an internal FK. We must map it to
        Company.procore_company_id for the Procore-Company-Id header.
        """
        conn = get_active_connection(self.db, self.user_id)
        if not conn:
            raise ProcoreNotConnected(details={"user_id": self.user_id})

        company = (
            self.db.query(Company)
            .filter(Company.id == cast(int, conn.company_id))
            .first()
        )
        if company is None:
            return ""
        pcid = cast(Optional[str], company.procore_company_id)
        return str(pcid) if pcid else ""
    
    # User & Company Methods
    async def get_current_user(self) -> Dict[str, Any]:
        """Get current authenticated user info"""
        return await self._request("GET", "/me")
    
    async def get_user(self, user_id: str) -> Dict[str, Any]:
        """Get user details by ID"""
        return await self._request("GET", f"/users/{user_id}")
    
    async def get_companies(self) -> List[Dict[str, Any]]:
        """List all companies user has access to"""
        data = await self._request("GET", "/companies")
        return self._ensure_list(data)
    
    async def get_company(self, company_id: str) -> Dict[str, Any]:
        """Get company details"""
        headers = {"Procore-Company-Id": company_id}
        return await self._request("GET", f"/companies/{company_id}", headers=headers)
    
    # Project Methods
    async def get_projects(self, company_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List all projects user has access to"""
        params = {}
        if company_id:
            params["company_id"] = company_id
        
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        data = await self._request("GET", "/projects", params=params, headers=headers)
        return self._ensure_list(data)
    
    async def get_project(self, project_id: str, company_id: Optional[str] = None) -> Dict[str, Any]:
        """Get project details"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request("GET", f"/projects/{project_id}", headers=headers)
    
    async def get_project_users(self, project_id: str, company_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get project team members"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        data = await self._request("GET", f"/projects/{project_id}/users", headers=headers)
        return self._ensure_list(data)
    
    async def get_project_companies(self, project_id: str, company_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get companies on project"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        data = await self._request("GET", f"/projects/{project_id}/companies", headers=headers)
        return self._ensure_list(data)
    
    # Submittals Methods
    async def get_submittals(
        self,
        project_id: str,
        company_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """List submittals for a project"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        request_params = {"project_id": project_id}
        if params:
            request_params.update(params)
        
        data = await self._request("GET", "/submittals", params=request_params, headers=headers)
        return self._ensure_list(data)
    
    async def get_submittal(
        self,
        submittal_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get submittal details"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "GET",
            f"/submittals/{submittal_id}",
            params={"project_id": project_id},
            headers=headers
        )
    
    async def create_submittal_response(
        self,
        submittal_id: str,
        project_id: str,
        response_data: Dict[str, Any],
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Submit review response to submittal"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "POST",
            f"/submittals/{submittal_id}/responses",
            params={"project_id": project_id},
            json_data=response_data,
            headers=headers
        )
    
    async def update_submittal(
        self,
        submittal_id: str,
        project_id: str,
        updates: Dict[str, Any],
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Update submittal"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "PATCH",
            f"/submittals/{submittal_id}",
            params={"project_id": project_id},
            json_data=updates,
            headers=headers
        )
    
    async def get_submittal_attachments(
        self,
        submittal_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Get submittal attachments"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        data = await self._request(
            "GET",
            f"/submittals/{submittal_id}/attachments",
            params={"project_id": project_id},
            headers=headers
        )
        return self._ensure_list(data)
    
    # RFIs Methods
    async def get_rfis(
        self,
        project_id: str,
        company_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """List RFIs for a project"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        request_params = {"project_id": project_id}
        if params:
            request_params.update(params)
        
        data = await self._request("GET", "/rfis", params=request_params, headers=headers)
        return self._ensure_list(data)
    
    async def get_rfi(
        self,
        rfi_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get RFI details"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "GET",
            f"/rfis/{rfi_id}",
            params={"project_id": project_id},
            headers=headers
        )
    
    async def create_rfi_response(
        self,
        rfi_id: str,
        project_id: str,
        response_data: Dict[str, Any],
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Submit response to RFI"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "POST",
            f"/rfis/{rfi_id}/responses",
            params={"project_id": project_id},
            json_data=response_data,
            headers=headers
        )
    
    # Drawings Methods
    async def get_drawings(
        self,
        project_id: str,
        company_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """List drawings for a project"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        request_params = {"project_id": project_id}
        if params:
            request_params.update(params)
        
        data = await self._request("GET", "/drawings", params=request_params, headers=headers)
        return self._ensure_list(data)
    
    async def get_drawing(
        self,
        drawing_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get drawing details"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "GET",
            f"/drawings/{drawing_id}",
            params={"project_id": project_id},
            headers=headers
        )
    
    async def download_drawing_file(
        self,
        drawing_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> bytes:
        """Download drawing PDF file"""
        access_token = await self._get_access_token()
        url = f"{self.base_url}/rest/{self.API_VERSION}/drawings/{drawing_id}/file"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Procore-Company-Id": company_id or self._get_company_id(),
        }
        
        params = {"project_id": project_id}
        
        endpoint = f"/drawings/{drawing_id}/file"
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.get(url, params=params, headers=headers)
                raise_for_procore_status(response, endpoint=endpoint, method="GET")
                return response.content
        except httpx.RequestError as e:
            raise ExternalServiceError(
                message="Failed to reach Procore",
                details={"upstream": "procore", "endpoint": endpoint, "method": "GET"},
            ) from e
    
    async def create_drawing_markup(
        self,
        drawing_id: str,
        project_id: str,
        markup_data: Dict[str, Any],
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Create markup on drawing"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "POST",
            f"/drawings/{drawing_id}/markups",
            params={"project_id": project_id},
            json_data=markup_data,
            headers=headers
        )
    
    # Inspections Methods
    async def get_checklist_lists(
        self,
        project_id: str,
        company_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """List Procore Checklist/Inspection lists for a project (falls back to /inspections)."""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id

        try:
            data = await self._request(
                "GET",
                f"/projects/{project_id}/checklist/lists",
                params=params,
                headers=headers,
            )
            return self._ensure_list(data)
        except ExternalServiceError:
            return await self.get_inspections(
                project_id=project_id,
                company_id=company_id,
                params=params,
            )

    async def get_inspections(
        self,
        project_id: str,
        company_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """List inspections for a project"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        request_params = {"project_id": project_id}
        if params:
            request_params.update(params)
        
        data = await self._request("GET", "/inspections", params=request_params, headers=headers)
        return self._ensure_list(data)
    
    async def get_inspection(
        self,
        inspection_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get inspection details"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "GET",
            f"/inspections/{inspection_id}",
            params={"project_id": project_id},
            headers=headers
        )
    
    async def create_inspection(
        self,
        project_id: str,
        inspection_data: Dict[str, Any],
        company_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Create inspection"""
        headers = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id
        
        return await self._request(
            "POST",
            "/inspections",
            params={"project_id": project_id},
            json_data=inspection_data,
            headers=headers
        )

    async def create_inspection_item(
        self,
        project_id: str,
        inspection_id: str,
        payload: Dict[str, Any],
        company_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create an inspection item (checklist item) for an existing inspection.

        Call after create_inspection to add item-level data. Accepts:
            - project_id (str): Procore project ID
            - inspection_id (str): Procore inspection ID from create_inspection
            - payload (dict): Translated item from translate_contract_to_procore_inspection_item_payload
            - company_id (str, optional): Procore company ID for header
        """
        headers: Dict[str, str] = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id

        return await self._request(
            "POST",
            f"/inspections/{inspection_id}/items",
            params={"project_id": project_id},
            json_data=payload,
            headers=headers,
        )

    # Observation Methods
    async def create_observation(
        self,
        project_id: str,
        payload: Dict[str, Any],
        company_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create an observation in Procore.

        Accepts:
            - project_id (str): Procore project ID for API context
            - payload (dict): Translated observation payload from translate_contract_to_procore_observation_payload
            - company_id (str, optional): Procore company ID for Procore-Company-Id header; uses active connection if omitted
        """
        headers: Dict[str, str] = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id

        return await self._request(
            "POST",
            "/observations",
            params={"project_id": project_id},
            json_data=payload,
            headers=headers,
        )

    async def create_punch_item(
        self,
        project_id: str,
        payload: Dict[str, Any],
        company_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a punch item in Procore.

        Accepts:
            - project_id (str): Procore project ID for API context
            - payload (dict): Translated punch item payload from translate_contract_to_procore_punch_item_payload
            - company_id (str, optional): Procore company ID for Procore-Company-Id header; uses active connection if omitted
        """
        headers: Dict[str, str] = {}
        if company_id:
            headers["Procore-Company-Id"] = company_id

        return await self._request(
            "POST",
            "/punch_items",
            params={"project_id": project_id},
            json_data=payload,
            headers=headers,
        )

    # Documents Methods
    async def download_document(
        self,
        document_id: str,
        project_id: str,
        company_id: Optional[str] = None
    ) -> bytes:
        """Download document file"""
        access_token = await self._get_access_token()
        url = f"{self.base_url}/rest/{self.API_VERSION}/documents/{document_id}/download"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Procore-Company-Id": company_id or self._get_company_id(),
        }
        
        params = {"project_id": project_id}
        
        endpoint = f"/documents/{document_id}/download"
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.get(url, params=params, headers=headers)
                raise_for_procore_status(response, endpoint=endpoint, method="GET")
                return response.content
        except httpx.RequestError as e:
            raise ExternalServiceError(
                message="Failed to reach Procore",
                details={"upstream": "procore", "endpoint": endpoint, "method": "GET"},
            ) from e
