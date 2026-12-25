"""
Pydantic schemas.

This file has been intentionally cleared. The project is keeping the FastAPI + SQLAlchemy
scaffolding, but removing the current table-specific schemas so new schemas can be defined
against the redesigned data model.
"""
# models/schemas.py
from pydantic import AliasChoices, BaseModel, EmailStr, Field, ConfigDict, field_validator, model_validator
from typing import Optional, List, Literal, Any, Dict
from datetime import datetime, date

from api.schemas.frontend_safe import sanitize_frontend_dict
from errors import job_error_payload, public_error_message

# User Schemas
class UserBase(BaseModel):
    email: EmailStr

class UserCreate(UserBase):
    pass

class UserResponse(UserBase):
    id: int
    created_at: datetime
    
    class Config:
        from_attributes = True  # Allows conversion from SQLAlchemy model

# Company Schemas
class CompanyBase(BaseModel):
    name: str
    procore_company_id: str

class CompanyCreate(CompanyBase):
    pass

class CompanyResponse(CompanyBase):
    id: int
    created_at: datetime
    
    class Config:
        from_attributes = True

# ============================================
# PROJECT SCHEMAS
# ============================================

ProjectStatus = Literal["active", "completed", "on_hold"]


class ProjectBase(BaseModel):
    company_id: int
    name: str = Field(..., min_length=1)
    status: ProjectStatus = "active"
    procore_project_id: Optional[str] = None


class ProjectCreate(ProjectBase):
    pass


class LocalProjectCreate(BaseModel):
    """Dashboard create: a name only. Documents are imported later."""

    name: str = Field(..., min_length=1, max_length=200)
    company_id: Optional[int] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1)
    status: Optional[ProjectStatus] = None
    procore_project_id: Optional[str] = None


class ProjectResponse(ProjectBase):
    id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ProjectListResponse(BaseModel):
    """Paginated list of projects."""
    items: List[ProjectResponse]
    total: int
    limit: int
    offset: int


# ============================================
# DASHBOARD SUMMARY (PROJECT-SCOPED)
# ============================================


class ProjectSummary(BaseModel):
    id: int
    name: str
    company_id: int
    procore_project_id: Optional[str] = None
    master_drawing_id: Optional[int] = Field(
        default=None,
        serialization_alias="masterDrawingId",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class CompanyContext(BaseModel):
    active_company_id: Optional[int] = None
    project_company_id: int
    matches_active_company: bool


DashboardSyncStatus = Literal["idle", "syncing", "error", "enqueue_failed"]


class SyncHealth(BaseModel):
    connected: bool
    sync_status: DashboardSyncStatus = "idle"
    project_last_sync_at: Optional[datetime] = None
    token_expires_at: Optional[datetime] = None
    error_message: Optional[str] = None


class CurrentDrawingSummary(BaseModel):
    id: int
    name: str
    updated_at: datetime


class ProjectInspectionCoverageMetric(BaseModel):
    """Backend-owned master inspection coverage (dashboard KPI)."""

    inspected_count: int = Field(..., serialization_alias="inspectedCount")
    total_masters_count: int = Field(..., serialization_alias="totalMastersCount")
    label: str

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class DiffRiskMetric(BaseModel):
    """High/critical diff exposure for storytelling KPIs."""

    unresolved_high_severity_count: int = Field(
        ...,
        serialization_alias="unresolvedHighSeverityCount",
    )
    label: str

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ProjectSummaryKpis(BaseModel):
    total_findings: int = 0
    open_findings: int = 0
    drawings_count: int = 0
    evidence_count: int = 0
    inspections_count: int = 0
    inspection_coverage: Optional[ProjectInspectionCoverageMetric] = Field(
        default=None,
        serialization_alias="inspectionCoverage",
    )
    high_severity_diff_risk: Optional[DiffRiskMetric] = None


class DashboardSummaryResponse(BaseModel):
    project: ProjectSummary
    company_context: CompanyContext
    sync_health: SyncHealth
    current_drawing: Optional[CurrentDrawingSummary] = None
    master_drawing: Optional[CurrentDrawingSummary] = Field(
        default=None,
        serialization_alias="masterDrawing",
    )
    kpis: ProjectSummaryKpis = Field(default_factory=ProjectSummaryKpis)

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

# ============================================
# INSIGHTS (FINDINGS) SCHEMAS
# Frontend contract: shared/schema.ts -> AIInsight (camelCase)
# ============================================


class WorkspaceLinkMetadata(BaseModel):
    project_id: int = Field(..., serialization_alias="projectId")
    master_drawing_id: int = Field(..., serialization_alias="masterDrawingId")
    inspection_run_id: Optional[int] = Field(
        default=None,
        serialization_alias="inspectionRunId",
    )
    overlay_id: Optional[int] = Field(default=None, serialization_alias="overlayId")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class FindingResponse(BaseModel):
    id: int
    project_id: int = Field(..., serialization_alias="projectId")
    title: str
    description: Optional[str] = None
    severity: Optional[str] = None
    type: Optional[str] = None
    created_at: Optional[str] = Field(default=None, serialization_alias="createdAt")
    workspace_link: Optional[WorkspaceLinkMetadata] = Field(
        default=None,
        serialization_alias="workspaceLink",
    )

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        serialize_by_alias=True,
    )

    @field_validator("created_at", mode="before")
    @classmethod
    def _created_at_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class InsightResponse(BaseModel):
    """Slim insight DTO (optional fields align with partial / embed use cases)."""

    id: str
    title: str
    body: Optional[str] = None
    type: Optional[str] = None
    workspace_link: Optional[WorkspaceLinkMetadata] = Field(
        default=None,
        serialization_alias="workspaceLink",
    )

    model_config = ConfigDict(populate_by_name=True)


AIInsightType = Literal["compliance", "deviation", "recommendation", "warning"]
AIInsightSeverity = Literal["low", "medium", "high", "critical"]


class AIInsightResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        coerce_numbers_to_str=True,
        serialize_by_alias=True,
    )

    # Store as snake_case in Python (matches ORM) but serialize as camelCase (matches frontend)
    id: str
    project_id: str = Field(serialization_alias="projectId")
    type: AIInsightType
    severity: AIInsightSeverity
    title: str
    description: str
    affected_items: List[str] = Field(default_factory=list, serialization_alias="affectedItems")
    created_at: datetime = Field(serialization_alias="createdAt")
    resolved: bool
    related_submittal_id: Optional[str] = Field(default=None, serialization_alias="relatedSubmittalId")
    related_rfi_id: Optional[str] = Field(default=None, serialization_alias="relatedRFIId")
    related_inspection_id: Optional[str] = Field(default=None, serialization_alias="relatedInspectionId")
    drawing_id: Optional[int] = Field(default=None, serialization_alias="relatedDrawingId")
    workspace_link: Optional[WorkspaceLinkMetadata] = Field(
        default=None,
        serialization_alias="workspaceLink",
    )

    @field_validator("affected_items", mode="before")
    @classmethod
    def _coerce_affected_items(cls, v):
        return [] if v is None else v


class InsightListResponse(BaseModel):
    """Paginated list of AI findings/insights."""
    items: List[AIInsightResponse]
    total: int
    limit: int
    offset: int

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class FindingListResponse(BaseModel):
    """Project-scoped findings list (dashboard)."""
    findings: List[FindingResponse]

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


# Procore Connection Schemas
class ProcoreTokenCreate(BaseModel):
    company_id: int
    access_token: str
    refresh_token: str
    token_expires_at: datetime
    procore_user_id: Optional[str] = None

class ProcoreTokenResponse(BaseModel):
    id: int
    company_id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


# ============================================
# DRAWINGS / UPLOAD SCHEMAS
# ============================================


class DrawingProgressSummary(BaseModel):
    """Reusable progress snapshot for workspace and dashboard (per master drawing)."""

    master_drawing_id: int = Field(..., serialization_alias="masterDrawingId")

    class Config:
        populate_by_name = True


class DrawingResponse(BaseModel):
    """Single drawing row for upload GET/POST and evidence context — matches shared `DrawingResponse`."""

    id: int
    project_id: Optional[int] = None
    name: str
    source: Optional[str] = None
    file_url: Optional[str] = None
    content_type: Optional[str] = None
    page_count: Optional[int] = None
    index_status: Optional[str] = None
    index_error: Optional[str] = None
    indexed_at: Optional[datetime] = None
    scale_json: Optional[dict[str, Any]] = None
    index_stats_json: Optional[dict[str, Any]] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class DrawingIndexStatusResponse(BaseModel):
    status: str
    stats: Optional[dict[str, Any]] = None
    scale: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    indexed_at: Optional[datetime] = None


class DrawingReindexResponse(BaseModel):
    job_id: int
    index_status: str


class DrawingTextElementResponse(BaseModel):
    id: int
    page: int
    text: str
    text_normalized: str
    bbox_json: dict[str, Any]
    legend_expansion: Optional[str] = None
    legend_codes_json: Optional[List[str]] = None
    source: str


class DrawingTextElementListResponse(BaseModel):
    items: List[DrawingTextElementResponse]
    total: int
    page: int
    limit: int


class DrawingSurveyPointResponse(BaseModel):
    id: int
    northing: float
    easting: float
    station: Optional[str] = None
    structure_label: Optional[str] = None
    label_bbox_json: dict[str, Any]
    page: int
    source: str


class DrawingSurveyPointListResponse(BaseModel):
    items: List[DrawingSurveyPointResponse]
    total: int
    page: int
    limit: int


class DrawingCompareRequest(BaseModel):
    sub_drawing_id: int = Field(
        ...,
        serialization_alias="subDrawingId",
        validation_alias=AliasChoices("subDrawingId", "sub_drawing_id"),
    )

    model_config = {"populate_by_name": True}


class DrawingSummary(BaseModel):
    id: int
    project_id: int = Field(..., serialization_alias="projectId")
    source: Optional[str] = None
    name: str
    file_url: Optional[str] = Field(default=None, serialization_alias="fileUrl")
    content_type: Optional[str] = Field(default=None, serialization_alias="contentType")
    page_count: Optional[int] = Field(default=None, serialization_alias="pageCount")
    upload_intent: Literal["master", "sub"] | None = Field(
        default=None,
        serialization_alias="uploadIntent",
        validation_alias=AliasChoices("uploadIntent", "upload_intent"),
    )

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        serialize_by_alias=True,
    )


class ProjectDrawingsResponse(BaseModel):
    """Response for GET /api/projects/{project_id}/drawings - list of drawing candidates."""

    drawings: List[DrawingSummary]


class DrawingDeleteSummaryResponse(BaseModel):
    """Pre-delete impact for GET .../drawings/{drawing_id}/delete-summary (modal confirmation)."""

    alignments_count: int = Field(..., serialization_alias="alignmentsCount")
    diffs_count: int = Field(..., serialization_alias="diffsCount")
    regions_count: int = Field(..., serialization_alias="regionsCount")
    overlays_count: int = Field(..., serialization_alias="overlaysCount")
    findings_with_drawing_count: int = Field(
        ...,
        serialization_alias="findingsWithDrawingCount",
    )
    evidence_links_count: int = Field(..., serialization_alias="evidenceLinksCount")
    is_canonical_master: bool = Field(..., serialization_alias="isCanonicalMaster")
    master_drawing_id: Optional[int] = Field(
        default=None,
        serialization_alias="masterDrawingId",
        description="Project's current canonical master id before delete (FK on projects).",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ProjectDrawingsListResponse(BaseModel):
    """Typed response for project drawings list - matches frontend ProjectDrawingsResponse."""

    drawings: List[DrawingSummary]

    model_config = ConfigDict(populate_by_name=True)


class DrawingCatalogResponse(BaseModel):
    """One page of drawings for a project picker."""

    drawings: List[DrawingSummary]
    total: int
    limit: int
    offset: int
    recent_count: int = Field(
        default=0,
        serialization_alias="recentCount",
        description="How many leading rows are the most recently uploaded matches.",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class DrawingRenditionResponse(BaseModel):
    page_number: int
    file_url: str
    mime_type: str
    width_px: Optional[int] = None
    height_px: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class DrawingViewerAssetResponse(BaseModel):
    id: int
    name: str
    file_url: str  # rendered image URL for workspace
    source_file_url: str  # original pdf/image file
    page_count: Optional[int] = None
    active_page: int = 1
    width_px: Optional[int] = None
    height_px: Optional[int] = None
    processing_status: str
    processing_error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class DrawingWorkspaceDrawingResponse(BaseModel):
    """Rendition-aware drawing payload for workspace viewer."""

    id: int
    name: str
    file_url: str = Field(..., serialization_alias="fileUrl")
    source_file_url: str = Field(..., serialization_alias="sourceFileUrl")
    page_count: int = Field(1, serialization_alias="pageCount")
    active_page: int = Field(1, serialization_alias="activePage")
    width_px: Optional[int] = Field(None, serialization_alias="widthPx")
    height_px: Optional[int] = Field(None, serialization_alias="heightPx")
    processing_status: str = Field(..., serialization_alias="processingStatus")
    processing_error: Optional[str] = Field(None, serialization_alias="processingError")
    index_status: Optional[str] = Field(None, serialization_alias="indexStatus")
    index_error: Optional[str] = Field(None, serialization_alias="indexError")
    scale_json: Optional[dict[str, Any]] = Field(None, serialization_alias="scaleJson")
    index_stats_json: Optional[dict[str, Any]] = Field(
        None,
        serialization_alias="indexStatsJson",
    )
    project_id: Optional[int] = Field(None, serialization_alias="projectId")
    source: Optional[str] = Field(None, serialization_alias="source")

    model_config = ConfigDict(populate_by_name=True)


class EvidenceRecordResponse(BaseModel):
    id: int
    type: str
    trade: Optional[str] = None
    spec_section: Optional[str] = None
    title: str
    status: Optional[str] = None
    source_id: Optional[str] = None
    text_content: Optional[str] = None
    dates: Optional[Dict[str, Any]] = None
    attachments_json: Optional[List[Any]] = None
    cross_refs_json: Optional[List[Any]] = None
    file_url: Optional[str] = None
    content_type: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class EvidenceRecordCreate(BaseModel):
    type: str
    title: str
    status: Optional[str] = "new"
    source_id: Optional[str] = None
    text_content: Optional[str] = None
    dates: Optional[Dict[str, Any]] = None
    attachments_json: Optional[List[Any]] = None
    cross_refs_json: Optional[List[Any]] = None


class EvidenceRecordUpdate(BaseModel):
    type: Optional[str] = None
    title: Optional[str] = None
    status: Optional[str] = None
    source_id: Optional[str] = None
    text_content: Optional[str] = None
    dates: Optional[Dict[str, Any]] = None
    attachments_json: Optional[List[Any]] = None
    cross_refs_json: Optional[List[Any]] = None


class EvidenceRecordListResponse(BaseModel):
    evidence_records: List[EvidenceRecordResponse]


class EvidenceListResponse(BaseModel):
    """Paginated list of document evidence records."""
    items: List[EvidenceRecordResponse]
    total: int
    limit: int
    offset: int


class RfiIngestionResponse(BaseModel):
    imported_count: int
    records: List[EvidenceRecordResponse]


class EvidenceDrawingLinkResponse(BaseModel):
    id: int
    project_id: int
    evidence_id: int
    drawing_id: int
    link_type: str
    matched_text: str | None = None
    confidence: float | None = None
    source: str
    is_primary: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None

    class Config:
        from_attributes = True


class EvidenceDrawingLinkCreate(BaseModel):
    drawing_id: int
    link_type: str = "manual"
    matched_text: Optional[str] = None
    confidence: Optional[float] = None
    source: str = "manual"
    is_primary: bool = False


class EvidenceDrawingLinkListResponse(BaseModel):
    links: List[EvidenceDrawingLinkResponse]


class EvidenceMatchReason(BaseModel):
    reason: str
    weight: float
    details: Optional[Dict[str, Any]] = None


class EvidenceContextMatch(BaseModel):
    evidence: EvidenceRecordResponse
    score: float
    reasons: List[EvidenceMatchReason]
    direct_links: List[EvidenceDrawingLinkResponse] = Field(default_factory=list, serialization_alias="directLinks")
    discipline_overlap: List[str] = Field(default_factory=list, serialization_alias="disciplineOverlap")
    revision_proximity_days: Optional[int] = Field(
        default=None,
        serialization_alias="revisionProximityDays",
    )


class EvidenceContextResponse(BaseModel):
    drawing: DrawingResponse
    matches: List[EvidenceContextMatch]


class InspectionListResponse(BaseModel):
    """Paginated list of inspection records (dict items)."""
    items: List[Dict[str, Any]]
    total: int
    limit: int
    offset: int


# ============================================
# DRAWING REGIONS / ALIGNMENTS (Phase 2)
# ============================================
#
# Coordinate system: Store geometry NORMALIZED (0-1). Do NOT use pixel coordinates.
# This prevents resolution mismatch across different display/export contexts.
#
# Rect: { "type": "rect", "x": 0.25, "y": 0.4, "width": 0.1, "height": 0.2 }
# Polygon: { "type": "polygon", "points": [[0.1, 0.2], [0.2, 0.25], ...] }


def _check_normalized(value: float, name: str) -> None:
    if not (0 <= value <= 1):
        raise ValueError(f"{name} must be 0-1 (normalized), got {value}")


class DrawingRegionCreate(BaseModel):
    label: str
    page: int = 1
    geometry: dict  # rect or polygon, all coords normalized 0-1
    polygon_points: Optional[List[List[float]]] = None
    inspection_type_tags: List[str] = Field(default_factory=list)
    location_tags: List[str] = Field(default_factory=list)

    @field_validator("geometry")
    @classmethod
    def geometry_normalized(cls, v: Any) -> Any:
        if not isinstance(v, dict):
            raise ValueError("geometry must be an object")
        gtype = v.get("type")
        if gtype == "rect":
            for key in ("x", "y", "width", "height"):
                if key in v:
                    val = v[key]
                    if not isinstance(val, (int, float)):
                        raise ValueError(f"{key} must be a number")
                    _check_normalized(float(val), key)
        elif gtype == "polygon":
            pts = v.get("points")
            if not isinstance(pts, list):
                raise ValueError("polygon must have points array")
            for i, p in enumerate(pts):
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    raise ValueError(f"point {i} must be [x, y]")
                _check_normalized(float(p[0]), f"points[{i}][0]")
                _check_normalized(float(p[1]), f"points[{i}][1]")
        else:
            raise ValueError("geometry.type must be 'rect' or 'polygon'")
        return v


class DrawingRegionUpdate(BaseModel):
    label: Optional[str] = None
    page: Optional[int] = None
    geometry: Optional[dict] = None
    polygon_points: Optional[List[List[float]]] = None
    inspection_type_tags: Optional[List[str]] = None
    location_tags: Optional[List[str]] = None

    @field_validator("geometry")
    @classmethod
    def geometry_normalized(cls, v: Any) -> Any:
        if v is None:
            return v
        if not isinstance(v, dict):
            raise ValueError("geometry must be an object")
        gtype = v.get("type")
        if gtype == "rect":
            for key in ("x", "y", "width", "height"):
                if key in v:
                    val = v[key]
                    if not isinstance(val, (int, float)):
                        raise ValueError(f"{key} must be a number")
                    _check_normalized(float(val), key)
        elif gtype == "polygon":
            pts = v.get("points")
            if not isinstance(pts, list):
                raise ValueError("polygon must have points array")
            for i, p in enumerate(pts):
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    raise ValueError(f"point {i} must be [x, y]")
                _check_normalized(float(p[0]), f"points[{i}][0]")
                _check_normalized(float(p[1]), f"points[{i}][1]")
        else:
            raise ValueError("geometry.type must be 'rect' or 'polygon'")
        return v


class DrawingRegionResponse(BaseModel):
    id: int
    master_drawing_id: int
    label: str
    page: int
    geometry: dict
    polygon_points: Optional[List[List[float]]] = None
    inspection_type_tags: List[str] = Field(default_factory=list)
    location_tags: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @field_validator("inspection_type_tags", "location_tags", mode="before")
    @classmethod
    def _coerce_null_tags(cls, value: Any) -> List[str]:
        return value if value is not None else []

    class Config:
        from_attributes = True


class RegionInspectionSummaryEntryResponse(BaseModel):
    region_id: int = Field(..., serialization_alias="regionId")
    master_drawing_id: int = Field(..., serialization_alias="masterDrawingId")
    state: str
    label: str
    bbox: List[float]
    location_tags: List[str] = Field(default_factory=list, serialization_alias="locationTags")
    inspection_type_tags: List[str] = Field(
        default_factory=list, serialization_alias="inspectionTypeTags"
    )
    latest_overlay_id: Optional[int] = Field(default=None, serialization_alias="latestOverlayId")
    latest_inspection_run_id: Optional[int] = Field(
        default=None, serialization_alias="latestInspectionRunId"
    )
    inspection_type: Optional[str] = Field(default=None, serialization_alias="inspectionType")
    inspection_status_display: Optional[str] = Field(
        default=None, serialization_alias="inspectionStatusDisplay"
    )
    inspection_date: Optional[date] = Field(default=None, serialization_alias="inspectionDate")
    procore_inspection_id: Optional[str] = Field(
        default=None, serialization_alias="procoreInspectionId"
    )

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        serialize_by_alias=True,
    )


class RegionInspectionSummaryResponse(BaseModel):
    items: List[RegionInspectionSummaryEntryResponse]


class DrawingAlignmentCreate(BaseModel):
    sub_drawing_id: int
    region_id: Optional[int] = None
    method: str  # manual | feature_match | vision


class AlignmentTransform(BaseModel):
    """
    Minimal transform JSON contract stored in drawing_alignments.transform.
    Homography/affine matrix mapping sub-drawing coords to master.
    """
    type: str  # e.g. "homography"
    matrix: List[float]  # 9 numbers for 3x3 homography
    confidence: float = Field(ge=0.0, le=1.0)
    page: int = 1


class DrawingTransformResponse(BaseModel):
    """
    Rich transform shape for production alignments.
    Supports affine/homography math, confidence + error metrics for QC.
    """
    type: str
    matrix: Optional[Dict[str, float]] = None
    homography: Optional[List[float]] = None
    confidence: Optional[float] = None
    residual_error: Optional[float] = None
    source_points: Optional[List[Dict[str, float]]] = None
    target_points: Optional[List[Dict[str, float]]] = None
    page: Optional[int] = None


class AlignmentUpdate(BaseModel):
    """Body for PATCH alignment status/transform."""
    status: Optional[str] = None  # queued | processing | complete | failed
    transform: Optional[AlignmentTransform] = None
    error_message: Optional[str] = None


class DrawingAlignmentResponse(BaseModel):
    id: int
    project_id: Optional[int] = Field(default=None, serialization_alias="projectId")
    master_drawing_id: int = Field(..., serialization_alias="masterDrawingId")
    sub_drawing_id: int = Field(..., serialization_alias="subDrawingId")
    transform_matrix: Optional[Dict[str, Any]] = Field(default=None, serialization_alias="transformMatrix", validation_alias="transform")
    alignment_status: Optional[str] = Field(default=None, serialization_alias="alignmentStatus", validation_alias="status")
    created_at: Optional[str] = Field(default=None, serialization_alias="createdAt")

    model_config = {"from_attributes": True, "populate_by_name": True}

    @field_validator("created_at", mode="before")
    @classmethod
    def _created_at_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class DrawingAlignmentListResponse(BaseModel):
    """Paginated list of drawing alignments."""
    items: List[DrawingAlignmentResponse]
    total: int
    limit: int
    offset: int


ReviewBadgeTone = Literal["changed", "passed", "failed"]
"""UI: amber / green / red for diff and region chrome (compare workspace)."""


class DrawingDiffRegion(BaseModel):
    """A single diff region; geometry normalized 0–1.

    API **geometry** for detector/compare output is ``bbox`` only (``x``, ``y``, ``width``, ``height``).
    Do not mix polygons/points with ``bbox`` on new writes; list GETs omit regions without a valid bbox.
    """

    page: Optional[int] = None
    bbox: Optional[Dict[str, Any]] = None
    change_type: Optional[str] = Field(default=None, serialization_alias="changeType")
    note: Optional[str] = None
    review_badge: Optional[ReviewBadgeTone] = Field(
        default=None,
        serialization_alias="reviewBadge",
        description="Inspection review tone from latest sheet- or region-scoped review.",
    )

    model_config = {"populate_by_name": True, "extra": "allow"}


class DrawingDiffCreate(BaseModel):
    """Body for POST create drawing diff (manual)."""
    alignment_id: int
    finding_id: Optional[int] = None
    summary: str
    severity: Literal["low", "medium", "high", "critical"]
    diff_regions: List[DrawingDiffRegion]
    change_details: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional structured metadata (semantic layer); geometry lives in diff_regions.",
    )
    semantic_summary: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional JSON semantic narrative (e.g. LLM); detector output may live in change_details.",
    )


class RunDrawingDiffRequest(BaseModel):
    """Body for POST run drawing diff pipeline."""
    alignment_id: int
    strategy: str = "default"


class DrawingDiffResponse(BaseModel):
    id: int
    alignment_id: int = Field(..., serialization_alias="alignmentId")
    summary: Optional[str] = None
    status: Optional[str] = Field(default=None, validation_alias="severity")
    resolved: bool = False
    diff_regions: List[DrawingDiffRegion] = Field(default_factory=list, serialization_alias="diffRegions")
    change_details: Optional[Dict[str, Any]] = Field(
        default=None,
        serialization_alias="changeDetails",
        description="Structured semantic / detector metadata (optional).",
    )
    semantic_summary: Optional[Dict[str, Any]] = Field(
        default=None,
        serialization_alias="semanticSummary",
        description="Optional JSON semantic narrative (e.g. LLM output).",
    )
    review_badge: Optional[ReviewBadgeTone] = Field(
        default=None,
        serialization_alias="reviewBadge",
        description="Inspection review tone; alignment-level unless per-region reviews apply.",
    )
    created_at: Optional[str] = Field(default=None, serialization_alias="createdAt")

    model_config = ConfigDict(from_attributes=True, populate_by_name=True, serialize_by_alias=True)

    @field_validator("diff_regions", mode="before")
    @classmethod
    def parse_diff_regions(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [DrawingDiffRegion.model_validate(x) if isinstance(x, dict) else x for x in v]
        return v

    @field_validator("created_at", mode="before")
    @classmethod
    def _created_at_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class DrawingDiffListResponse(BaseModel):
    """Paginated list of diffs."""
    items: List[DrawingDiffResponse]
    total: int
    limit: int
    offset: int


class DrawingOverlayDrawingSummary(BaseModel):
    """Minimal drawing payload for overlay/comparison: URL + type + page count (no inference on client)."""

    id: int
    name: str
    file_url: str = Field(..., serialization_alias="fileUrl")
    content_type: Optional[str] = Field(default=None, serialization_alias="contentType")
    page_count: Optional[int] = Field(default=None, serialization_alias="pageCount")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


TransformKind = Literal["identity", "affine", "homography"]


class DrawingAlignmentTransformResponse(BaseModel):
    """Structured alignment transform for rendering (matrix + type + confidence)."""

    type: TransformKind
    matrix: List[float]
    confidence: Optional[float] = None
    meta: Optional[Dict[str, Any]] = None
    page: int = Field(
        default=1,
        ge=1,
        description="1-based drawing page this transform applies to (default 1).",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class DrawingOverlaySubDrawingSummary(BaseModel):
    """Sub drawing identity for overlay alignment rows (sidebar labels)."""

    id: int
    name: str

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class DrawingAlignmentOverlayResponse(BaseModel):
    """Alignment row with transform and status for workspace overlay flows."""

    id: int
    method: str
    status: str
    alignment_status: Optional[str] = Field(
        default=None,
        serialization_alias="alignmentStatus",
        description="Same as status; mirrors list/history payloads for UI.",
    )
    sub_drawing: DrawingOverlaySubDrawingSummary = Field(..., serialization_alias="subDrawing")
    created_at: Optional[str] = Field(default=None, serialization_alias="createdAt")
    transform: Optional[DrawingAlignmentTransformResponse] = None
    error_message: Optional[str] = Field(default=None, serialization_alias="errorMessage")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    @field_validator("error_message", mode="before")
    @classmethod
    def _public_alignment_error(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return public_error_message(str(value))

    @field_validator("created_at", mode="before")
    @classmethod
    def _created_at_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class DrawingComparisonWorkspaceResponse(BaseModel):
    master_drawing: DrawingOverlayDrawingSummary = Field(..., serialization_alias="masterDrawing")
    sub_drawing: DrawingOverlayDrawingSummary = Field(..., serialization_alias="subDrawing")
    alignment: DrawingAlignmentOverlayResponse
    diffs: List[DrawingDiffResponse] = Field(default_factory=list)
    inspection_coverage: Optional[ProjectInspectionCoverageMetric] = Field(
        default=None,
        serialization_alias="inspectionCoverage",
        description="Master inspection coverage; same semantics as dashboard KPIs.",
    )
    high_severity_diff_risk: Optional[DiffRiskMetric] = Field(
        default=None,
        serialization_alias="highSeverityDiffRisk",
        description="Project-scoped unresolved high/critical diffs (optional sidebar badge).",
    )
    review_badge: Optional[ReviewBadgeTone] = Field(
        default=None,
        serialization_alias="reviewBadge",
        description="Latest sheet-scoped (alignment-wide) inspection review tone for workspace chrome.",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class DrawingBasicSummary(BaseModel):
    id: int
    name: str

    model_config = {"from_attributes": True}


class DrawingAlignmentHistoryResponse(BaseModel):
    id: int
    project_id: Optional[int] = Field(default=None, serialization_alias="projectId")
    master_drawing_id: int = Field(..., serialization_alias="masterDrawingId")
    sub_drawing_id: int = Field(..., serialization_alias="subDrawingId")
    alignment_status: Optional[str] = Field(
        default=None,
        serialization_alias="alignmentStatus",
        validation_alias="status",
    )
    transform_matrix: Optional[Dict[str, Any]] = Field(
        default=None,
        serialization_alias="transformMatrix",
        validation_alias="transform",
    )
    created_at: Optional[str] = Field(default=None, serialization_alias="createdAt")
    sub_drawing: DrawingBasicSummary = Field(..., serialization_alias="subDrawing")

    model_config = {"from_attributes": True, "populate_by_name": True}

    @model_validator(mode="before")
    @classmethod
    def _infer_from_orm(cls, data: Any) -> Any:
        """When validating from ORM, infer project_id and build sub_drawing from relationships."""
        if isinstance(data, dict):
            return data
        sd = getattr(data, "sub_drawing", None)
        if sd is None:
            return data
        md = getattr(data, "master_drawing", None)
        return {
            "id": getattr(data, "id", 0),
            "project_id": getattr(md, "project_id", None) if md else None,
            "master_drawing_id": getattr(data, "master_drawing_id", 0),
            "sub_drawing_id": getattr(data, "sub_drawing_id", 0),
            "alignment_status": getattr(data, "status", None),
            "transform_matrix": getattr(data, "transform", None),
            "created_at": getattr(data, "created_at", None),
            "sub_drawing": DrawingBasicSummary(
                id=getattr(sd, "id", 0),
                name=getattr(sd, "name", ""),
            ),
        }

    @field_validator("created_at", mode="before")
    @classmethod
    def _created_at_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class DrawingAlignmentHistoryListResponse(BaseModel):
    alignments: List[DrawingAlignmentHistoryResponse] = Field(
        default_factory=list,
        serialization_alias="alignments",
    )

    model_config = {"populate_by_name": True}


class DrawingDiffRegionResponse(BaseModel):
    page: Optional[int] = None
    bbox: Optional[Dict[str, Any]] = None
    change_type: Optional[str] = Field(default=None, serialization_alias="changeType")
    note: Optional[str] = None

    model_config = {"populate_by_name": True}


class DrawingDiffHistoryResponse(BaseModel):
    id: int
    alignment_id: int = Field(..., serialization_alias="alignmentId")
    summary: Optional[str] = None
    severity: Optional[str] = None
    resolved: bool = False
    created_at: Optional[str] = Field(default=None, serialization_alias="createdAt")
    diff_regions: List[DrawingDiffRegionResponse] = Field(
        default_factory=list,
        serialization_alias="diffRegions",
    )
    change_details: Optional[Dict[str, Any]] = Field(
        default=None,
        serialization_alias="changeDetails",
    )
    semantic_summary: Optional[Dict[str, Any]] = Field(
        default=None,
        serialization_alias="semanticSummary",
    )

    model_config = {"from_attributes": True, "populate_by_name": True}

    @field_validator("diff_regions", mode="before")
    @classmethod
    def parse_diff_regions(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [
                DrawingDiffRegionResponse.model_validate(x) if isinstance(x, dict) else x
                for x in v
            ]
        return v

    @field_validator("created_at", mode="before")
    @classmethod
    def _created_at_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class DrawingDiffHistoryListResponse(BaseModel):
    diffs: List[DrawingDiffHistoryResponse] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class InspectionReviewSubmit(BaseModel):
    """Mark an inspection run (optionally a region or overlay) passed or failed."""

    outcome: Literal["passed", "failed"]
    region_id: Optional[int] = Field(default=None, serialization_alias="regionId")
    overlay_id: Optional[int] = Field(default=None, serialization_alias="overlayId")
    notes: Optional[str] = None
    reviewer_user_id: Optional[int] = Field(default=None, serialization_alias="reviewerUserId")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class DrawingInspectionReviewResponse(BaseModel):
    id: int
    inspection_run_id: int = Field(..., serialization_alias="inspectionRunId")
    overlay_id: Optional[int] = Field(default=None, serialization_alias="overlayId")
    region_id: Optional[int] = Field(default=None, serialization_alias="regionId")
    status: str
    reviewer_user_id: Optional[int] = Field(default=None, serialization_alias="reviewerUserId")
    notes: Optional[str] = None
    passed_at: Optional[str] = Field(default=None, serialization_alias="passedAt")

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        serialize_by_alias=True,
    )

    @field_validator("passed_at", mode="before")
    @classmethod
    def _passed_at_to_str(cls, v: Any) -> Any:
        if v is None:
            return None
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v) if v else None


class DrawingInspectionReviewListResponse(BaseModel):
    items: List[DrawingInspectionReviewResponse] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


# ============================================
# INSPECTION RUNS / OVERLAYS / GEOMETRY
# ============================================
#
# Geometry contract (MVP): normalized coords 0-1 in master space
# { "page": 1, "type": "polygon", "points": [{"x":0.1,"y":0.2}, ...], "label": "...", "confidence": 0.88 }
#


class OverlayPoint(BaseModel):
    """Normalized point in master drawing space (0-1)."""
    x: float = Field(ge=0.0, le=1.0, description="Normalized x (0-1)")
    y: float = Field(ge=0.0, le=1.0, description="Normalized y (0-1)")


OverlayGeometryType = Literal["polygon", "rect"]


class OverlayGeometry(BaseModel):
    """Validated geometry for overlays; normalized 0-1 in master drawing space."""
    page: int = Field(ge=1, description="Page number (1-based)")
    type: OverlayGeometryType
    points: List[OverlayPoint]
    label: str = ""
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)

    @field_validator("points")
    @classmethod
    def points_non_empty(cls, v: List[OverlayPoint]) -> List[OverlayPoint]:
        if not v:
            raise ValueError("points must not be empty")
        return v


# ----- Request bodies -----


class InspectionRunCreate(BaseModel):
    """Body for POST create inspection run."""
    master_drawing_id: int
    evidence_id: Optional[int] = None
    inspection_type: Optional[str] = None  # allow override
    skip_pipeline: bool = True  # only create the run row; document upload follows


class ProcoreWritebackRequest(BaseModel):
    """Body for POST Procore writeback."""
    inspection_run_id: int
    mode: Literal["dry_run", "commit"]


class InspectionItemWritebackRequest(BaseModel):
    """Body for POST Procore inspection items writeback (items only; inspection header must exist)."""
    inspection_run_id: int
    mode: Literal["dry_run", "commit"]


class InspectionItemWritebackResponse(BaseModel):
    """Response for inspection items writeback. mode indicates what was done."""
    mode: str  # "dry_run" | "commit"
    inspection_items_contract: Optional[list] = None  # dry_run: derived item contract
    inspection_item_payloads: Optional[list] = None  # dry_run: translated item payloads
    procore_inspection_items: Optional[list] = None  # commit: created items from Procore


class ObservationWritebackRequest(BaseModel):
    """Body for POST Procore observation writeback (Finding → Procore Observation)."""
    finding_id: int
    mode: Literal["dry_run", "commit"]


class PunchItemWritebackRequest(BaseModel):
    """Body for POST Procore punch item writeback (Finding → Procore Punch Item)."""
    finding_id: int
    mode: Literal["dry_run", "commit"]


class PunchItemWritebackResponse(BaseModel):
    """Response for punch item writeback. mode indicates what was done."""
    mode: str  # "dry_run" | "commit"
    contract: Optional[dict] = None  # dry_run: normalized contract
    payload: Optional[dict] = None  # dry_run: Procore payload that would be sent
    procore_punch_item: Optional[dict] = None  # commit: created punch item from Procore


class ObservationWritebackResponse(BaseModel):
    """Response for observation writeback. mode indicates what was done."""
    mode: str  # "dry_run" | "commit"
    contract: Optional[dict] = None  # dry_run: normalized contract
    payload: Optional[dict] = None  # dry_run: Procore payload that would be sent
    procore_observation: Optional[dict] = None  # commit: created observation from Procore


class ProcoreWritebackResponse(BaseModel):
    """Response for Procore writeback. mode indicates what was done."""
    mode: str  # "dry_run" | "commit"
    payload: Optional[dict] = None
    committed: Optional[bool] = None  # commit: True if write succeeded, False otherwise
    procore_response: Optional[dict] = None  # commit: Procore API response (nullable)
    message: Optional[str] = None


# ----- Response models -----


class InspectionRunResponse(BaseModel):
    id: int
    project_id: int
    master_drawing_id: int
    evidence_id: Optional[int] = None
    inspection_type: Optional[str] = None
    status: str
    procore_inspection_id: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    # indexing | matching | investigating while queued/processing; stuck before auto-heal
    activity: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("error_message", mode="before")
    @classmethod
    def _public_run_error(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return public_error_message(str(value))


class InspectionResultResponse(BaseModel):
    id: int
    inspection_run_id: int
    outcome: str
    notes: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DrawingOverlayResponse(BaseModel):
    id: int
    master_drawing_id: int
    inspection_run_id: Optional[int] = None
    region_id: Optional[int] = Field(default=None, serialization_alias="regionId")
    diff_id: Optional[int] = None
    geometry: dict  # OverlayGeometry structure (validated on create)
    status: str
    label: Optional[str] = None
    severity: Optional[str] = None
    confidence_label: Optional[str] = Field(default=None, serialization_alias="confidenceLabel")
    inspection_date: Optional[date] = Field(default=None, serialization_alias="inspectionDate")
    tags_json: Optional[dict] = Field(default=None, serialization_alias="tagsJson")
    meta: Optional[dict] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    @field_validator("meta", mode="before")
    @classmethod
    def _sanitize_overlay_meta(cls, value: Any) -> Any:
        return sanitize_frontend_dict(value)


class InspectionRunListResponse(BaseModel):
    """Paginated list of inspection runs."""
    items: List[InspectionRunResponse]
    total: int
    limit: int
    offset: int


class InspectionRunProgressResponse(BaseModel):
    """Coarse pipeline progress for an active inspection run."""

    run_id: int
    job_id: Optional[int] = None
    mode: Optional[str] = None
    phase: Optional[str] = None
    updated_at: Optional[str] = None
    models: Optional[dict[str, Any]] = None
    current: Optional[dict[str, Any]] = None
    steps: Optional[list[dict[str, Any]]] = None
    error: Optional[str] = None

    model_config = ConfigDict(extra="allow")


class InspectionRunReprocessResponse(BaseModel):
    """Queued inspection pipeline job (index, match, or both)."""

    inspection_run_id: int
    job_id: int
    status: str = "processing"

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class InspectionRunEvidenceUploadResponse(BaseModel):
    evidence_id: int
    overlays_created: int
    unresolved_count: int
    untagged_region_count: int
    overlay_ids: List[int]
    master_index_status: str = "pending"
    master_index_ready: bool = False


# Job Queue Schemas
class JobCreate(BaseModel):
    user_id: int
    company_id: int
    job_type: str
    input_data: dict

class JobError(BaseModel):
    code: str
    message: str
    details: Optional[dict[str, Any]] = None


class JobResponse(BaseModel):
    id: int
    user_id: int
    company_id: int
    project_id: Optional[int] = None
    job_type: str
    status: str
    input_data: Optional[dict] = None
    output_url: Optional[str] = None
    error_message: Optional[str] = None
    error: Optional[JobError] = None
    created_at: datetime

    @model_validator(mode="before")
    @classmethod
    def _attach_job_error(cls, data: Any) -> Any:
        if isinstance(data, dict):
            status = data.get("status")
            error_code = data.get("error_code")
            error_message = data.get("error_message")
            error_details = data.get("error_details")
            payload = data
        else:
            status = getattr(data, "status", None)
            error_code = getattr(data, "error_code", None)
            error_message = getattr(data, "error_message", None)
            error_details = getattr(data, "error_details", None)
            payload = {
                "id": getattr(data, "id", None),
                "user_id": getattr(data, "user_id", None),
                "company_id": getattr(data, "company_id", None),
                "project_id": getattr(data, "project_id", None),
                "job_type": getattr(data, "job_type", None),
                "status": status,
                "input_data": getattr(data, "input_data", None),
                "output_url": getattr(data, "output_url", None),
                "error_message": error_message,
                "created_at": getattr(data, "created_at", None),
                "started_at": getattr(data, "started_at", None),
                "completed_at": getattr(data, "completed_at", None),
            }
        failure = job_error_payload(
            status=str(status) if status is not None else None,
            error_code=str(error_code) if error_code else None,
            error_message=str(error_message) if error_message is not None else None,
            error_details=error_details if isinstance(error_details, dict) else None,
        )
        if failure is not None:
            payload["error"] = failure
            payload["error_message"] = failure.get("message")
        elif error_message is not None:
            payload["error_message"] = public_error_message(str(error_message))
        return payload

    class Config:
        from_attributes = True


class JobListResponse(BaseModel):
    jobs: List[JobResponse]

# Usage Log Schemas
class UsageLogCreate(BaseModel):
    user_id: int
    company_id: Optional[int] = None
    action: str
    resource_type: Optional[str] = None
    processing_time: Optional[float] = None
    metadata: Optional[dict] = None

class UsageLogResponse(UsageLogCreate):
    id: int
    created_at: datetime
    
    class Config:
        from_attributes = True

# User Settings Schemas
class UserSettingsUpdate(BaseModel):
    detection_mode: Optional[str] = None
    clash_threshold: Optional[float] = None
    auto_markup: Optional[bool] = None
    email_notifications: Optional[bool] = None
    slack_webhook: Optional[str] = None
    preferences: Optional[dict] = None

class UserSettingsResponse(BaseModel):
    id: int
    user_id: int
    detection_mode: str
    clash_threshold: float
    auto_markup: bool
    email_notifications: bool
    updated_at: datetime
    
    class Config:
        from_attributes = True
