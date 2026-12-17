export type DrawingSummary = {
  id: number;
  projectId: number;
  source?: string | null;
  name: string;
  fileUrl?: string | null;
  contentType?: string | null;
  pageCount?: number | null;
};

/** Rendition-aware drawing payload for workspace viewer (GET /projects/:id/drawings/:id) */
export type DrawingWorkspaceDrawing = {
  id: number;
  name: string;
  fileUrl: string;
  sourceFileUrl: string;
  pageCount: number;
  activePage: number;
  widthPx?: number | null;
  heightPx?: number | null;
  processingStatus: string;
  processingError?: string | null;
  projectId?: number | null;
  source?: string | null;
};

export type ProjectDrawingCandidate = {
  id: number;
  projectId: number;
  name: string;
  source?: string | null;
  fileUrl?: string | null;
  contentType?: string | null;
  pageCount?: number | null;
};

export type ProjectDrawingsResponse = {
  drawings: ProjectDrawingCandidate[];
};

/** One page from GET /api/projects/{id}/drawings/catalog. */
export type DrawingCatalogOrder = "uploaded_asc" | "uploaded_desc";

export type DrawingCatalogResponse = {
  drawings: ProjectDrawingCandidate[];
  total: number;
  limit: number;
  offset: number;
  /** Leading rows that are the most recently uploaded matches. */
  recentCount: number;
};

export type NormalizedPoint = {
  x: number;
  y: number;
};

export type NormalizedRect = {
  x: number;
  y: number;
  width: number;
  height: number;
};

/** Overlay / inspection UI chrome (amber=changed, green=passed, red=failed). */
export type ReviewBadgeTone = "changed" | "passed" | "failed";

/** Normalized geometry for inspection overlays (rect, polygon, polyline, or line segments). */
export type DrawingDiffRegion = {
  id?: string | number;
  page?: number | null;
  shapeType?: "rect" | "polygon" | "polyline" | "line_segments" | null;
  scopeKind?: string | null;
  rect?: NormalizedRect | null;
  points?: NormalizedPoint[] | null;
  /** Independent normalized segments for utility highlights (each pair is one sheet line). */
  segments?: [NormalizedPoint, NormalizedPoint][] | null;
  bbox?: {
    x: number;
    y: number;
    width: number;
    height: number;
  } | null;
  changeType?: string | null;
  note?: string | null;
  reviewBadge?: ReviewBadgeTone | null;
};

export type DrawingResponse = DrawingSummary;

export type WorkspaceRouteParams = {
  projectId?: string;
  drawingId?: string;
};
