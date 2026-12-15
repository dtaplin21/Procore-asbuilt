import { sql } from "drizzle-orm";
import { pgTable, text, varchar, integer, timestamp, boolean } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod";

// Project status types
export type ProjectStatus = "active" | "completed" | "on_hold";
export type SubmittalStatus = "pending" | "approved" | "rejected" | "in_review" | "revise_resubmit";
export type RFIStatus = "open" | "answered" | "closed" | "overdue";
export type InspectionStatus = "scheduled" | "in_progress" | "passed" | "failed" | "pending";
export type ObjectStatus = "not_started" | "pending_shop_drawing" | "shop_drawing_approved" | "installed" | "inspected" | "as_built";

// Project interface
export interface Project {
  id: string;
  name: string;
  address: string;
  status: ProjectStatus;
  procoreId?: string;
  procoreSynced: boolean;
  lastSyncedAt?: string;
  totalSubmittals: number;
  pendingSubmittals: number;
  totalRFIs: number;
  openRFIs: number;
  totalInspections: number;
  passedInspections: number;
}

export type InsertProject = Omit<Project, "id">;

// ----------------------------
// Project API types (matches backend ProjectCreate, ProjectUpdate, ProjectResponse, ProjectListResponse)
// ----------------------------

export interface ProjectCreate {
  company_id: number;
  name: string;
  status?: ProjectStatus;
  procore_project_id?: string | null;
}

export interface ProjectUpdate {
  name?: string | null;
  status?: ProjectStatus | null;
  procore_project_id?: string | null;
}

export interface ProjectResponse {
  id: number;
  company_id: number;
  name: string;
  status: ProjectStatus;
  procore_project_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectListResponse {
  items: ProjectResponse[];
  total: number;
  limit: number;
  offset: number;
}

// ----------------------------
// Drawing API types (matches backend DrawingResponse in models/schemas.py)
// ----------------------------

/** Upload / generic drawing row — same fields as Pydantic `DrawingResponse` (not `DrawingSummary`). Wire is snake_case (use `upload_intent`, not camelCase, when reading JSON). */
export interface DrawingResponse {
  id: number;
  project_id: number;
  name: string;
  source: string;
  file_url?: string | null;
  content_type?: string | null;
  page_count?: number | null;
  index_status?: string | null;
  index_error?: string | null;
  indexed_at?: string | null;
  scale_json?: Record<string, unknown> | null;
  index_stats_json?: Record<string, unknown> | null;
  upload_intent?: "master" | "sub" | null;
  created_at: string;
  updated_at: string;
}

/** GET /api/projects/{project_id}/drawings/{drawing_id}/delete-summary — camelCase JSON. */
export interface DrawingDeleteSummaryResponse {
  alignmentsCount: number;
  diffsCount: number;
  regionsCount: number;
  overlaysCount: number;
  findingsWithDrawingCount: number;
  evidenceLinksCount: number;
  isCanonicalMaster: boolean;
  /** Project canonical master id before delete; null if none. */
  masterDrawingId: number | null;
}

// ----------------------------
// Evidence API types (matches backend EvidenceRecordResponse, EvidenceListResponse)
// ----------------------------

export interface EvidenceRecordResponse {
  id: number;
  type: string;
  trade?: string | null;
  spec_section?: string | null;
  title: string;
  file_url?: string | null;
  content_type?: string | null;
  created_at: string;
}

export interface EvidenceListResponse {
  items: EvidenceRecordResponse[];
  total: number;
  limit: number;
  offset: number;
}

// ----------------------------
// Drawing Region API types (matches backend DrawingRegionCreate, DrawingRegionResponse)
// geometry: rect { type, x, y, width, height } or polygon { type, points } — normalized 0-1
// ----------------------------

export interface DrawingRegionRectGeometry {
  type: "rect";
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface DrawingRegionPolygonGeometry {
  type: "polygon";
  points: [number, number][];
}

export type DrawingRegionGeometry =
  | DrawingRegionRectGeometry
  | DrawingRegionPolygonGeometry;

export interface DrawingRegionCreate {
  label: string;
  page?: number;
  geometry: DrawingRegionGeometry;
  /** Optional normalized polygon detail; null for simple rects. */
  polygon_points?: Array<[number, number]> | null;
  inspection_type_tags?: string[];
  location_tags?: string[];
}

export interface DrawingRegionUpdate {
  label?: string;
  page?: number;
  geometry?: DrawingRegionGeometry;
  polygon_points?: Array<[number, number]> | null;
  inspection_type_tags?: string[];
  location_tags?: string[];
}

export interface DrawingRegionResponse {
  id: number;
  master_drawing_id: number;
  label: string;
  page: number;
  geometry: DrawingRegionGeometry;
  polygon_points?: Array<[number, number]> | null;
  inspection_type_tags: string[];
  location_tags: string[];
  created_at: string;
  updated_at: string;
}

export type RegionViewerState = "hidden" | "inspected";

export interface RegionInspectionSummaryEntry {
  regionId: number;
  masterDrawingId: number;
  state: RegionViewerState;
  label: string;
  bbox: [number, number, number, number];
  locationTags: string[];
  inspectionTypeTags: string[];
  latestOverlayId?: number | null;
  latestInspectionRunId?: number | null;
  inspectionType?: string | null;
  inspectionStatusDisplay?: string | null;
  inspectionDate?: string | null;
  procoreInspectionId?: string | null;
}

export interface RegionInspectionSummaryResponse {
  items: RegionInspectionSummaryEntry[];
}

// ----------------------------
// Drawing Alignment API types (matches backend DrawingAlignmentCreate, DrawingAlignmentResponse, AlignmentUpdate)
// ----------------------------

export interface DrawingAlignmentCreate {
  sub_drawing_id: number;
  region_id?: number | null;
  method: string; // "manual" | "feature_match" | "vision"
}

/**
 * Persisted alignment row — `id` is always set (list selection, rerun POST `alignment_id`, deep links).
 * Extended by {@link DrawingAlignmentResponse} and {@link DrawingAlignmentOverlayResponse}.
 */
export interface DrawingAlignmentPersisted {
  id: number;
}

/**
 * Persisted alignment from the alignments API. Backend always returns `id` for saved rows.
 * **Rerun diff** (`POST .../diffs` with `alignment_id`) requires this stable numeric `id`.
 */
export interface DrawingAlignmentResponse extends DrawingAlignmentPersisted {
  master_drawing_id: number;
  sub_drawing_id: number;
  region_id?: number | null;
  method: string;
  transform?: Record<string, unknown> | null;
  status: string;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface AlignmentUpdate {
  status?: string | null;
  transform?: Record<string, unknown> | null;
  error_message?: string | null;
}

export interface DrawingAlignmentListResponse {
  items: DrawingAlignmentResponse[];
  total: number;
  limit: number;
  offset: number;
}

// ----------------------------
// Drawing workspace overlay — POST /compare (snake_case; typed transform matrix)
// ----------------------------

/** Aligns with backend TransformKind / overlay transform JSON. */
export type DrawingTransformType = "identity" | "affine" | "homography";

/**
 * Homography (9) or affine (6 or 9) coefficients as flat numbers — never `any`.
 *
 * **Affine (6 or 9 numbers)** — typically 2×3 as six floats; the API may also send a full row-major
 * 3×3 (nine floats) where the bottom row is `[0, 0, 1]` (same 2×3 block in the first six entries).
 * CSS `matrix(a, b, c, d, e, f)` uses columns `[[a, c, e], [b, d, f]]`, so convert in one place
 * (see `toCssMatrix` in `AlignedSubOverlay.tsx`): `matrix(a, c, b, d, tx, ty)`.
 *
 * **Homography (9)** — row-major 3×3; the affine/CSS path uses the first two rows as above.
 */
export interface DrawingTransform {
  type: DrawingTransformType;
  matrix: number[];
  confidence?: number | null;
  meta?: Record<string, unknown> | null;
  /** 1-based drawing page this transform applies to; default 1 when omitted. */
  page?: number | null;
}

export interface DrawingOverlayDrawingSummary {
  id: number;
  name: string;
  file_url: string;
  content_type?: string | null;
  page_count?: number | null;
}

/**
 * POST /compare alignment payload. `transform` is null when alignment is queued, failed, or not yet computed.
 * (Wire JSON may use camelCase aliases depending on client; this is the logical contract.)
 * `id` is required once the alignment is persisted — use it for rerun alongside list/history rows.
 */
export interface DrawingAlignmentOverlayResponse extends DrawingAlignmentPersisted {
  method: string;
  status: string;
  transform: DrawingTransform | null;
  error_message?: string | null;
}

/** Part 6 — master inspection coverage KPI (dashboard). */
export interface ProjectInspectionCoverageMetric {
  inspectedCount: number;
  totalMastersCount: number;
  label: string;
}

/** @deprecated Compare workspace removed; use {@link ProjectInspectionCoverageMetric}. */
export interface ProjectComparisonProgressMetric {
  compared_count: number;
  total_relevant_count: number;
  label: string;
}

/** Part 6 — high/critical unresolved diff exposure. */
export interface DiffRiskMetric {
  unresolved_high_severity_count: number;
  label: string;
}

/** Part 6 — workspace bundle for drawing comparison UI. */
export interface DrawingComparisonWorkspaceResponse {
  master_drawing: DrawingOverlayDrawingSummary;
  sub_drawing: DrawingOverlayDrawingSummary;
  alignment: DrawingAlignmentOverlayResponse;
  diffs: unknown[];
  comparison_progress?: ProjectComparisonProgressMetric | null;
  /** Latest sheet-scoped inspection review tone: changed | passed | failed (UI amber/green/red). */
  review_badge?: "changed" | "passed" | "failed" | null;
}

// Submittal (Shop Drawing) interface
export interface Submittal {
  id: string;
  projectId: string;
  number: string;
  title: string;
  description: string;
  status: SubmittalStatus;
  specSection: string;
  submittedBy: string;
  submittedDate: string;
  dueDate: string;
  aiScore?: number;
  aiAnalysis?: string;
  objectsCovered: string[];
  attachmentCount: number;
  revisionNumber: number;
}

export type InsertSubmittal = Omit<Submittal, "id">;

// RFI interface
export interface RFI {
  id: string;
  projectId: string;
  number: string;
  subject: string;
  question: string;
  status: RFIStatus;
  priority: "low" | "medium" | "high" | "critical";
  createdBy: string;
  assignedTo: string;
  createdDate: string;
  dueDate: string;
  answeredDate?: string;
  answer?: string;
  drawingReferences: string[];
  aiSuggestedResponse?: string;
}

export type InsertRFI = Omit<RFI, "id">;

// Inspection interface
export interface Inspection {
  id: string;
  projectId: string;
  number: string;
  title: string;
  type: string;
  status: InspectionStatus;
  scheduledDate: string;
  completedDate?: string;
  inspector: string;
  location: string;
  checklist: InspectionChecklistItem[];
  photos: string[];
  notes?: string;
  aiFindings: string[];
}

export interface InspectionChecklistItem {
  id: string;
  item: string;
  passed: boolean | null;
  notes?: string;
}

export type InsertInspection = Omit<Inspection, "id">;

// Drawing Object interface (for object recognition)
export interface DrawingObject {
  id: string;
  projectId: string;
  drawingId: string;
  objectType: string;
  objectId: string;
  status: ObjectStatus;
  x: number;
  y: number;
  width: number;
  height: number;
  linkedSubmittalId?: string;
  linkedInspectionId?: string;
  metadata: Record<string, string>;
}

export type InsertDrawingObject = Omit<DrawingObject, "id">;

// AI Insight interface
/** Deep link into workspace (matches backend WorkspaceLinkMetadata). */
export interface WorkspaceLinkMetadata {
  projectId: number;
  masterDrawingId: number;
  inspectionRunId?: number | null;
  overlayId?: number | null;
}

export interface AIInsight {
  id: string;
  projectId: string;
  type: "compliance" | "deviation" | "recommendation" | "warning";
  severity: "low" | "medium" | "high" | "critical";
  title: string;
  description: string;
  affectedItems: string[];
  createdAt: string;
  resolved: boolean;
  relatedSubmittalId?: string;
  relatedRFIId?: string;
  relatedInspectionId?: string;
  workspaceLink?: WorkspaceLinkMetadata;
}

export type InsertAIInsight = Omit<AIInsight, "id">;

/** Single finding row from GET /api/projects/{id}/findings (matches backend FindingResponse). */
export interface FindingResponse {
  id: number;
  projectId: number;
  title: string;
  description?: string | null;
  severity?: string | null;
  type?: string | null;
  createdAt?: string | null;
  workspaceLink?: WorkspaceLinkMetadata;
}

/** Response for GET /api/projects/{id}/findings (matches backend FindingListResponse). */
export type FindingListResponse = {
  findings: FindingResponse[];
};

/** Paginated response for insights (matches backend InsightListResponse). */
export interface InsightListResponse {
  items: AIInsight[];
  total: number;
  limit: number;
  offset: number;
}

// Drawing Diff types (matches backend DrawingDiffResponse, RunDrawingDiffRequest)
export type DrawingDiffSeverity = "low" | "medium" | "high" | "critical";

/** Body for POST run drawing diff pipeline (matches backend RunDrawingDiffRequest). */
export interface RunDrawingDiffRequest {
  alignment_id: number;
  strategy?: string;
}

export interface DrawingDiffRegion {
  page: number;
  type: "rect" | "polygon";
  points: number[][];
  label?: string;
  confidence: number;
}

export interface DrawingDiff {
  id: number;
  alignmentId: number;
  findingId: number | null;
  summary: string;
  severity: DrawingDiffSeverity;
  /** When false, diff counts toward unresolved high/critical KPIs. */
  resolved?: boolean;
  diffRegions: DrawingDiffRegion[];
  createdAt: string;
}

/** Single diff item (matches backend DrawingDiffResponse; snake_case from API). */
export interface DrawingDiffResponse {
  id: number;
  alignment_id: number;
  finding_id: number | null;
  summary: string;
  severity: DrawingDiffSeverity;
  resolved?: boolean;
  diff_regions: DrawingDiffRegion[];
  /** Structured semantic / detector metadata (optional). */
  changeDetails?: Record<string, unknown> | null;
  /** Optional JSON semantic narrative (e.g. LLM). */
  semanticSummary?: Record<string, unknown> | null;
  /** Inspection review tone (alignment-level). */
  reviewBadge?: "changed" | "passed" | "failed" | null;
  created_at: string;
}

/** Paginated list of diffs (API response shape; items use snake_case from backend). */
export interface DrawingDiffsListResponse {
  items: DrawingDiffResponse[];
  total: number;
  limit: number;
  offset: number;
}

// Inspection runs (Phase 4 pipeline)
export interface InspectionRun {
  id: number;
  project_id: number;
  master_drawing_id: number;
  evidence_id: number | null;
  inspection_type: string | null;
  status: string;
  procore_inspection_id?: string | null;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  /** While queued/processing: indexing | matching | investigating | stuck */
  activity?: string | null;
}

export interface InspectionRunListResponse {
  items: InspectionRun[];
  total: number;
  limit: number;
  offset: number;
}

export interface RunInspectionRequest {
  master_drawing_id: number;
  evidence_id?: number | null;
  inspection_type?: string | null;
  /** When true, only create the run — document upload uses POST .../runs/{id}/evidence. */
  skip_pipeline?: boolean;
}

/** Human pass/fail review — scoped to alignment (legacy) or inspection run. */
export interface DrawingInspectionReview {
  id: number;
  alignment_id: number | null;
  inspection_run_id: number | null;
  region_id: number | null;
  status: string;
  reviewer_user_id: number | null;
  notes: string | null;
  passed_at: string | null;
}

export interface InspectionReviewSubmit {
  outcome: "passed" | "failed";
  region_id?: number | null;
  notes?: string | null;
  reviewer_user_id?: number | null;
}

export interface DrawingInspectionReviewListResponse {
  items: DrawingInspectionReview[];
}

// Drawing overlays (inspection or diff geometry on master drawing)
export interface DrawingOverlay {
  id: number;
  master_drawing_id: number;
  inspection_run_id: number | null;
  diff_id: number | null;
  geometry: Record<string, unknown>;
  status: string;
  label?: string | null;
  severity?: string | null;
  confidenceLabel?: string | null;
  inspectionDate?: string | null;
  tagsJson?: Record<string, unknown> | null;
  region_id?: number | null;
  meta: Record<string, unknown> | null;
  created_at: string;
}

// Procore Connection Status
export interface ProcoreConnection {
  connected: boolean;
  lastSyncedAt?: string;
  syncStatus: "idle" | "syncing" | "error" | "enqueue_failed";
  projectsLinked: number;
  errorMessage?: string;
}

// Dashboard Stats
export interface DashboardStats {
  totalProjects: number;
  activeProjects: number;
  totalSubmittals: number;
  pendingReview: number;
  approvedToday: number;
  openRFIs: number;
  overdueRFIs: number;
  scheduledInspections: number;
  passRate: number;
  aiInsightsCount: number;
  criticalAlerts: number;
}

// ----------------------------
// Dashboard summary (project-level overview)
// ----------------------------

// A minimal project summary returned by the dashboard endpoint. This mirrors
// ``ProjectSummary`` on the backend and is intentionally small so the UI can
// show basic information even before the full project record is fetched.
// New fields use camelCase in JSON (`masterDrawingId`) per backend aliases.
export interface ProjectSummary {
  id: number;
  name: string;
  company_id: number;
  procore_project_id?: string | null;
  /** Canonical master drawing id; camelCase in JSON from the API. */
  masterDrawingId?: number | null;
}

// Active company context information used for display/validation.
// Uses snake_case to match API response.
export interface CompanyContext {
  active_company_id?: number | null;
  project_company_id: number;
  matches_active_company: boolean;
}

// Synchronization health status shown on the dashboard header.
// Uses snake_case to match API response.
export interface SyncHealth {
  connected: boolean;
  sync_status: "idle" | "syncing" | "error" | "enqueue_failed";
  project_last_sync_at?: string | null;
  token_expires_at?: string | null;
  error_message?: string | null;
}

/** Mirrors backend `CurrentDrawingSummary`; JSON uses string timestamps, not `Date`. */
export interface CurrentDrawingSummary {
  id: number;
  name: string;
  /** Backend `datetime` → ISO string in JSON; parse in UI if you need `Date`. */
  updated_at: string;
}

/** @alias CurrentDrawingSummary */
export type CurrentDrawing = CurrentDrawingSummary;

/**
 * Part 6 — dashboard KPI metrics (`inspectionCoverage`, `high_severity_diff_risk`).
 * The same endpoint also returns count fields; keep them required so they match the API.
 */
export interface ProjectSummaryKpis {
  inspectionCoverage?: ProjectInspectionCoverageMetric | null;
  high_severity_diff_risk?: DiffRiskMetric | null;
  total_findings: number;
  open_findings: number;
  drawings_count: number;
  evidence_count: number;
  inspections_count: number;
}

// Part 6 — top-level dashboard summary (GET /api/projects/{project_id}/dashboard/summary).
// Mirrors `DashboardSummaryResponse` in backend; optional fields only where the API omits them.
export interface DashboardSummaryResponse {
  project: ProjectSummary;
  company_context: CompanyContext;
  sync_health: SyncHealth;
  /** `None` / omitted when no current drawing; never use as the workspace route id source. */
  current_drawing?: CurrentDrawingSummary | null;
  /** Canonical master sheet (same shape as `CurrentDrawingSummary`); camelCase key `masterDrawing` in JSON. */
  masterDrawing?: CurrentDrawingSummary | null;
  kpis: ProjectSummaryKpis;
}

/** @alias DashboardSummaryResponse */
export type DashboardSummary = DashboardSummaryResponse;

// ----------------------------
// Inspection runs (Phase 4 pipeline)
// ----------------------------

/** Single inspection run (API response shape; snake_case from backend). */
export interface InspectionRun {
  id: number;
  project_id: number;
  master_drawing_id: number;
  evidence_id: number | null;
  inspection_type: string | null;
  status: string;
  procore_inspection_id?: string | null;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  activity?: string | null;
}

/** Paginated list of inspection runs. */
export interface InspectionRunListResponse {
  items: InspectionRun[];
  total: number;
  limit: number;
  offset: number;
}

/** Body for POST create inspection run. */
export interface RunInspectionRequest {
  master_drawing_id: number;
  evidence_id?: number | null;
  inspection_type?: string | null;
  /** When true, only create the run — document upload uses POST .../runs/{id}/evidence. */
  skip_pipeline?: boolean;
}

/** Drawing overlay (API response shape; snake_case from backend). */
export interface DrawingOverlay {
  id: number;
  master_drawing_id: number;
  inspection_run_id: number | null;
  diff_id: number | null;
  geometry: Record<string, unknown>;
  status: string;
  label?: string | null;
  severity?: string | null;
  confidenceLabel?: string | null;
  inspectionDate?: string | null;
  tagsJson?: Record<string, unknown> | null;
  region_id?: number | null;
  meta: Record<string, unknown> | null;
  created_at: string;
}

/** Response from POST .../inspections/runs/{run_id}/evidence (document pipeline). */
export interface InspectionRunEvidenceUploadResponse {
  evidence_id: number;
  overlays_created: number;
  unresolved_count: number;
  untagged_region_count: number;
  overlay_ids: number[];
}

// Procore writeback (Phase 5)
export interface ProcoreWritebackRequest {
  inspection_run_id: number;
  mode: "dry_run" | "commit";
}

export interface ProcoreWritebackResponse {
  mode: "dry_run" | "commit";
  payload?: unknown;
  committed?: boolean;
  message?: string;
  procore_response?: unknown | null;
}

// Job Queue (matches backend JobResponse)
export type JobError = {
  code: string;
  message: string;
  details?: Record<string, unknown> | null;
};

export type JobResponse = {
  id: number;
  user_id?: number | null;
  company_id?: number | null;
  project_id?: number | null;
  job_type: string;
  status: string;
  input_data?: Record<string, unknown> | null;
  output_url?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  error_message?: string | null;
  error?: JobError | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type JobListResponse = {
  jobs: JobResponse[];
};
