import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { 
  Layers, 
  Search, 
  Filter, 
  ZoomIn,
  Move,
  MousePointer,
  Grid3X3,
  List,
  Eye,
  AlertTriangle,
  Loader2,
  Trash2,
  Plus,
} from "lucide-react";
import { Link } from "wouter";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import DrawingComparisonWorkspace from "@/components/drawings/DrawingComparisonWorkspace";
import { DrawingCatalogSelect } from "@/components/drawings/drawing_catalog_select";
import { DeleteDrawingDialog } from "@/components/drawings/DeleteDrawingDialog";
import { useAuth } from "@/contexts/auth_context";
import { UploadDrawingModal } from "@/components/drawing-workspace/UploadDrawingModal";
import type {
  DrawingObject,
  DrawingOverlay,
  ObjectStatus,
} from "@shared/schema";
import { useDrawingOverlays, useInspectionRun, useInspectionRuns } from "@/hooks/use-inspection-runs";
import { useRegionInspectionSummary } from "@/hooks/use-region-inspection-summary";
import { useCanonicalMasterDrawing } from "@/hooks/use_canonical_master_drawing";
import { useObjectsQueryParams } from "@/hooks/use_objects_query_params";
import { apiUrl } from "@/lib/api/base_url";
import { useDrawingIndexStatus } from "@/hooks/use_drawing_index_status";
import {
  formatDrawingIndexSummary,
  isDrawingIndexInProgress,
} from "@/lib/drawing-index/format_index_summary";
import { fetchMasterDrawing } from "@/lib/api/drawing_workspace";
import type { RenderableRegion } from "@/lib/drawing-regions/region_display";
import { objectsPagePathWithParams } from "@/lib/objectsRoute";
import { useActiveProject } from "@/contexts/active_project_context";
import { toast } from "@/hooks/use-toast";
import { ErrorState } from "@/components/error-state";
import { getErrorMessage } from "@/lib/errors";
import { replaceDashboardProjectIdInUrl } from "@/lib/active_project";
import {
  setDrawingReturnPath,
  setLastProjectIdForWorkspaceFallback,
  setWorkspaceReturnPath,
} from "@/lib/workspace-return-path";

/**
 * `/objects?projectId=…&drawingId=…` — project from active context; drawing from
 * deep-link `drawingId`, else canonical master from dashboard summary.
 */
function parseNumericParam(value: string | undefined): number | null {
  if (value === undefined) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

const INSPECTION_DRAWING_SOURCES = new Set(["inspection_evidence", "linked_evidence"]);

function isInspectionDrawingSource(source: string | null | undefined): boolean {
  return INSPECTION_DRAWING_SOURCES.has((source ?? "").trim().toLowerCase());
}

const statusConfig: Record<ObjectStatus, { label: string; color: string }> = {
  not_started: { label: "Not Started", color: "bg-foreground/30" },
  pending_shop_drawing: { label: "Pending Shop Drawing", color: "bg-primary/50" },
  shop_drawing_approved: { label: "Shop Drawing Approved", color: "bg-primary" },
  installed: { label: "Installed", color: "bg-primary/70" },
  inspected: { label: "Inspected", color: "bg-primary/80" },
  as_built: { label: "As-Built Complete", color: "bg-primary" },
};

function dashboardHrefForProject(projectId: number | null): string {
  if (projectId == null) return "/";
  return `/?projectId=${projectId}`;
}

export default function Objects({ procoreUserId }: { procoreUserId?: string | null }) {
  const { projectId: activeProjectId, projectName: activeProjectName } =
    useActiveProject();
  const {
    projectId: projectIdFromUrlRaw,
    drawingId: drawingIdFromUrlRaw,
    runId: runIdFromUrlRaw,
    overlayId: overlayIdFromUrlRaw,
    regionId: regionIdFromUrlRaw,
    setProject,
    setDrawing,
    setRun,
    setOverlay,
    setRegion,
  } = useObjectsQueryParams();

  const drawingIdFromUrl = parseNumericParam(drawingIdFromUrlRaw);
  const selectedProjectId = activeProjectId;

  const {
    masterDrawingId: canonicalMasterId,
    name: canonicalMasterName,
    isLoading: canonicalLoading,
  } = useCanonicalMasterDrawing(selectedProjectId);

  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [selectedTool, setSelectedTool] = useState<"select" | "pan" | "zoom">("select");
  const [fitToken, setFitToken] = useState(0);
  const [selectedMasterDrawingId, setSelectedMasterDrawingId] = useState<number | null>(null);

  /** Sync active project into URL when landing via sidebar (not a picker). */
  useEffect(() => {
    if (activeProjectId == null) return;
    if (projectIdFromUrlRaw != null) return;
    // React Router can lag a wouter navigation. The address bar is the source of
    // truth for whether this page already has a project id.
    const urlProjectId = new URLSearchParams(window.location.search).get("projectId");
    if (urlProjectId) return;
    setProject(String(activeProjectId));
  }, [activeProjectId, projectIdFromUrlRaw, setProject]);

  const masterWorkspaceQuery = useQuery({
    queryKey: [
      "objects-workspace-drawing",
      selectedProjectId,
      selectedMasterDrawingId,
    ] as const,
    queryFn: () =>
      fetchMasterDrawing(selectedProjectId!, selectedMasterDrawingId!),
    enabled:
      selectedProjectId != null &&
      selectedMasterDrawingId != null &&
      selectedProjectId > 0 &&
      selectedMasterDrawingId > 0,
    refetchInterval: (query) => {
      const status = (query.state.data?.processingStatus ?? "").toLowerCase();
      return status === "pending" || status === "processing" ? 2000 : false;
    },
  });

  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [uploadDialogOpen, setUploadDialogOpen] = useState(false);
  const drawingIndexQuery = useDrawingIndexStatus(
    selectedProjectId,
    selectedMasterDrawingId,
  );
  const indexSummary = formatDrawingIndexSummary(drawingIndexQuery.data);
  const indexInProgress = isDrawingIndexInProgress(drawingIndexQuery.data?.status);

  const { data: objects, isLoading, error: objectsError } = useQuery<DrawingObject[]>({
    queryKey: ["/api/objects"],
  });

  const overlayProjectId =
    selectedProjectId != null ? String(selectedProjectId) : null;
  const overlayDrawingId =
    selectedMasterDrawingId != null ? String(selectedMasterDrawingId) : null;

  const selectedInspectionRunId = useMemo(() => {
    return parseNumericParam(runIdFromUrlRaw);
  }, [runIdFromUrlRaw]);

  const inspectionRunsQuery = useInspectionRuns(
    selectedProjectId,
    selectedMasterDrawingId != null
      ? { masterDrawingId: selectedMasterDrawingId, limit: 100 }
      : undefined,
    undefined,
  );
  const selectedRunQuery = useInspectionRun(selectedProjectId, selectedInspectionRunId);
  const selectedRun = selectedRunQuery.data ?? null;
  const runBelongsToOpenDrawing =
    selectedRun != null &&
    selectedMasterDrawingId != null &&
    Number(selectedRun.master_drawing_id) === selectedMasterDrawingId;
  const overlayRunId = runBelongsToOpenDrawing ? runIdFromUrlRaw ?? null : null;

  const {
    data: overlays = [],
    isLoading: overlaysLoading,
    isError: overlaysFailed,
    error: overlaysError,
  } = useDrawingOverlays({
    projectId: overlayProjectId ?? undefined,
    drawingId: overlayDrawingId ?? undefined,
    runId: overlayRunId,
    enabled: runBelongsToOpenDrawing,
  });
  const regionSummaryQuery = useRegionInspectionSummary({
    projectId: selectedProjectId,
    masterDrawingId: selectedMasterDrawingId,
    inspectionRunId: runBelongsToOpenDrawing ? selectedInspectionRunId : null,
  });

  const handleSelectInspectionRun = useCallback(
    (runId: number | null) => {
      setRun(runId != null ? String(runId) : null);
    },
    [setRun],
  );

  const handleOverlayClick = useCallback(
    (overlay: DrawingOverlay) => {
      setOverlay(String(overlay.id));
    },
    [setOverlay],
  );

  const handleRegionClick = useCallback(
    (region: RenderableRegion) => {
      setRegion(String(region.entry.regionId));
    },
    [setRegion],
  );

  useEffect(() => {
    if (selectedProjectId === null) {
      setSelectedMasterDrawingId(null);
      return;
    }
    if (canonicalLoading) {
      return;
    }

    if (drawingIdFromUrl !== null) {
      if (
        masterWorkspaceQuery.data != null &&
        Number(masterWorkspaceQuery.data.id) === drawingIdFromUrl &&
        isInspectionDrawingSource(masterWorkspaceQuery.data.source)
      ) {
        if (canonicalMasterId != null) {
          setSelectedMasterDrawingId(canonicalMasterId);
          setDrawing(String(selectedProjectId), String(canonicalMasterId));
        } else {
          setSelectedMasterDrawingId(null);
        }
        return;
      }
      setSelectedMasterDrawingId(drawingIdFromUrl);
      return;
    }

    if (selectedInspectionRunId != null) {
      if (selectedRunQuery.isPending) {
        return;
      }
      const runDrawingId =
        selectedRun != null ? Number(selectedRun.master_drawing_id) : null;
      if (runDrawingId != null && Number.isFinite(runDrawingId) && runDrawingId > 0) {
        setSelectedMasterDrawingId(runDrawingId);
        setDrawing(String(selectedProjectId), String(runDrawingId));
        return;
      }
    }

    if (canonicalMasterId != null) {
      setSelectedMasterDrawingId(canonicalMasterId);
      setDrawing(String(selectedProjectId), String(canonicalMasterId));
      return;
    }

    setSelectedMasterDrawingId(null);
  }, [
    selectedProjectId,
    canonicalLoading,
    drawingIdFromUrl,
    canonicalMasterId,
    selectedInspectionRunId,
    selectedRunQuery.isPending,
    selectedRun,
    masterWorkspaceQuery.data,
    setDrawing,
  ]);

  const handleChooseDrawing = useCallback(
    (drawingId: number) => {
      setSelectedMasterDrawingId(drawingId);
      if (selectedProjectId != null) {
        setDrawing(String(selectedProjectId), String(drawingId));
      }
    },
    [selectedProjectId, setDrawing],
  );

  const masterDrawingName = useMemo(() => {
    if (selectedMasterDrawingId == null) return null;
    if (selectedMasterDrawingId === canonicalMasterId && canonicalMasterName) {
      return canonicalMasterName;
    }
    if (masterWorkspaceQuery.data?.name) return masterWorkspaceQuery.data.name;
    return `Drawing ${selectedMasterDrawingId}`;
  }, [
    selectedMasterDrawingId,
    canonicalMasterId,
    canonicalMasterName,
    masterWorkspaceQuery.data?.name,
  ]);

  /** Keep sidebar Workspace + return path aligned with Objects project / master selection. */
  useEffect(() => {
    if (
      selectedProjectId == null ||
      selectedMasterDrawingId == null ||
      selectedProjectId <= 0 ||
      selectedMasterDrawingId <= 0
    ) {
      return;
    }
    const path = objectsPagePathWithParams({
      projectId: String(selectedProjectId),
      drawingId: String(selectedMasterDrawingId),
      runId: runIdFromUrlRaw,
      overlayId: overlayIdFromUrlRaw,
      regionId: regionIdFromUrlRaw,
    });
    if (overlayIdFromUrlRaw) {
      setWorkspaceReturnPath(path);
    } else {
      setDrawingReturnPath(
        String(selectedProjectId),
        String(selectedMasterDrawingId),
        runIdFromUrlRaw ?? null,
      );
    }
    setLastProjectIdForWorkspaceFallback(selectedProjectId);
  }, [
    selectedProjectId,
    selectedMasterDrawingId,
    runIdFromUrlRaw,
    overlayIdFromUrlRaw,
    regionIdFromUrlRaw,
  ]);

  const filteredObjects = objects?.filter((obj) => {
    const matchesSearch = 
      obj.objectId.toLowerCase().includes(searchQuery.toLowerCase()) ||
      obj.objectType.toLowerCase().includes(searchQuery.toLowerCase());
    
    const matchesStatus = statusFilter === "all" || obj.status === statusFilter;
    
    return matchesSearch && matchesStatus;
  });

  // Group objects by type for statistics
  const objectStats = objects?.reduce((acc, obj) => {
    if (!acc[obj.objectType]) {
      acc[obj.objectType] = { total: 0, byStatus: {} as Record<string, number> };
    }
    acc[obj.objectType].total++;
    acc[obj.objectType].byStatus[obj.status] = (acc[obj.objectType].byStatus[obj.status] || 0) + 1;
    return acc;
  }, {} as Record<string, { total: number; byStatus: Record<string, number> }>);

  return (
    <div className="mx-auto w-full max-w-[1800px] space-y-6 p-4 md:p-6" data-testid="objects-page">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2" data-testid="text-page-title">
            <Layers className="w-6 h-6 text-muted-foreground" />
            Drawings
          </h1>
          <p className="text-muted-foreground">
            Mark inspected areas on the sheet with a finger. Choose a color, drag, then save.
          </p>
          {activeProjectId != null && activeProjectName ? (
            <p className="mt-2 text-sm text-muted-foreground" data-testid="objects-project-header">
              Project:{" "}
              <span className="font-medium text-foreground">{activeProjectName}</span>
              {" · "}
              <Link
                href={dashboardHrefForProject(activeProjectId)}
                className="text-primary hover:underline"
                onClick={() => {
                  replaceDashboardProjectIdInUrl(String(activeProjectId));
                }}
                data-testid="objects-change-project-link"
              >
                Change on Dashboard
              </Link>
            </p>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground" data-testid="objects-no-project">
              No project selected.{" "}
              <Link href="/" className="text-primary hover:underline">
                Choose a project on the Dashboard
              </Link>
              .
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant={viewMode === "grid" ? "default" : "outline"}
            size="icon"
            onClick={() => setViewMode("grid")}
            data-testid="button-view-grid"
          >
            <Grid3X3 className="w-4 h-4" />
          </Button>
          <Button
            variant={viewMode === "list" ? "default" : "outline"}
            size="icon"
            onClick={() => setViewMode("list")}
            data-testid="button-view-list"
          >
            <List className="w-4 h-4" />
          </Button>
        </div>
      </div>

      {/* Drawing Viewer — master sheet source (master candidates only) */}
      <Card>
        <CardHeader className="space-y-4 pb-4">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div className="space-y-1">
              <CardTitle className="shrink-0">Master sheet</CardTitle>
              {selectedProjectId != null ? (
                <div className="space-y-1">
                  <div className="space-y-1" data-testid="objects-master-header">
                    <p className="text-sm text-muted-foreground">Drawing</p>
                    {canonicalLoading ? (
                      <p className="text-sm text-muted-foreground">Loading…</p>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2">
                        <DrawingCatalogSelect
                          projectId={selectedProjectId}
                          selectedDrawingId={selectedMasterDrawingId}
                          selectedName={masterDrawingName}
                          onSelect={handleChooseDrawing}
                        />
                        <div className="flex min-w-[220px] flex-col gap-1">
                          <p className="text-sm text-muted-foreground">Inspection</p>
                          <Select
                            value={
                              selectedInspectionRunId != null
                                ? String(selectedInspectionRunId)
                                : undefined
                            }
                            onValueChange={(value) => {
                              handleSelectInspectionRun(Number(value));
                            }}
                          >
                            <SelectTrigger
                              className="w-[240px]"
                              data-testid="objects-inspection-select"
                            >
                              <SelectValue placeholder="Select inspection" />
                            </SelectTrigger>
                            <SelectContent>
                              {(inspectionRunsQuery.data?.items ?? []).map((run) => (
                                <SelectItem key={run.id} value={String(run.id)}>
                                  #{run.id}
                                  {run.inspection_type ? ` · ${run.inspection_type}` : ""}
                                  {run.procore_inspection_id
                                    ? ` · ${run.procore_inspection_id}`
                                    : ""}
                                </SelectItem>
                              ))}
                              {selectedRun != null &&
                              !(inspectionRunsQuery.data?.items ?? []).some(
                                (run) => run.id === selectedRun.id,
                              ) ? (
                                <SelectItem value={String(selectedRun.id)}>
                                  #{selectedRun.id}
                                  {selectedRun.inspection_type
                                    ? ` · ${selectedRun.inspection_type}`
                                    : ""}
                                </SelectItem>
                              ) : null}
                            </SelectContent>
                          </Select>
                          {(inspectionRunsQuery.data?.total ?? 0) >
                          (inspectionRunsQuery.data?.items.length ?? 0) ? (
                            <p className="text-xs text-muted-foreground">
                              Showing the newest {inspectionRunsQuery.data?.items.length} of{" "}
                              {inspectionRunsQuery.data?.total} inspections on this drawing.
                            </p>
                          ) : null}
                        </div>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          data-testid="objects-upload-drawing-button"
                          onClick={() => setUploadDialogOpen(true)}
                        >
                          <Plus className="mr-1.5 h-3.5 w-3.5" />
                          Add drawing
                        </Button>
                      </div>
                    )}
                  </div>
                  {selectedMasterDrawingId != null && indexInProgress ? (
                    <p
                      className="flex items-center gap-2 text-xs text-muted-foreground"
                      data-testid="objects-index-status-banner"
                    >
                      <Loader2 className="h-3 w-3 animate-spin" />
                      Indexing…
                    </p>
                  ) : null}
                  {selectedMasterDrawingId != null &&
                  drawingIndexQuery.data?.status === "failed" ? (
                    <p className="text-xs text-destructive" data-testid="objects-index-error">
                      Index failed
                      {drawingIndexQuery.data.error
                        ? `: ${drawingIndexQuery.data.error}`
                        : ""}
                    </p>
                  ) : null}
                  {selectedMasterDrawingId != null ? (
                    <div className="flex flex-wrap items-center gap-2 pt-0.5">
                      {indexSummary ? (
                        <p
                          className="text-xs text-muted-foreground"
                          data-testid="objects-index-summary"
                        >
                          {indexSummary}
                        </p>
                      ) : null}
                      {isAdmin ? (
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className="text-destructive hover:text-destructive"
                          data-testid="objects-delete-upload-button"
                          onClick={() => setDeleteDialogOpen(true)}
                        >
                          <Trash2 className="mr-1.5 h-3.5 w-3.5" />
                          Delete upload
                        </Button>
                      </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
            <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:flex-1 sm:justify-end">
              <div className="flex items-center gap-1 bg-muted rounded-lg p-1 shrink-0">
                <Button
                  variant={selectedTool === "select" ? "secondary" : "ghost"}
                  size="icon"
                  onClick={() => setSelectedTool("select")}
                  data-testid="tool-select"
                >
                  <MousePointer className="w-4 h-4" />
                </Button>
                <Button
                  variant={selectedTool === "pan" ? "secondary" : "ghost"}
                  size="icon"
                  onClick={() => setSelectedTool("pan")}
                  data-testid="tool-pan"
                  aria-label="Pan"
                >
                  <Move className="w-4 h-4" />
                </Button>
                <Button
                  variant={selectedTool === "zoom" ? "secondary" : "ghost"}
                  size="icon"
                  onClick={() => setSelectedTool("zoom")}
                  data-testid="tool-zoom"
                  aria-label="Zoom"
                >
                  <ZoomIn className="w-4 h-4" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setFitToken((token) => token + 1)}
                  data-testid="tool-full-view"
                >
                  Full view
                </Button>
              </div>
            </div>
          </div>
        </CardHeader>
        <CardContent className="pt-0">
          <div className="grid grid-cols-1 gap-4">
            <div className="flex flex-col gap-2">
              <div className="relative min-h-[70vh] overflow-hidden rounded-lg border bg-muted/30">
                {!selectedProjectId ? (
                <div className="flex min-h-[320px] flex-col items-center justify-center gap-2 border-2 border-dashed border-muted-foreground/25 p-8 text-center text-muted-foreground">
                  <Layers className="h-12 w-12 opacity-50" />
                  <p className="font-medium">Drawing canvas</p>
                  <p className="text-sm">
                    Choose a project on the{" "}
                    <Link href="/" className="text-primary hover:underline">
                      Dashboard
                    </Link>{" "}
                    to load a sheet.
                  </p>
                </div>
              ) : !selectedMasterDrawingId ? (
                <div className="flex min-h-[320px] flex-col items-center justify-center gap-2 border-2 border-dashed border-muted-foreground/25 p-8 text-center text-muted-foreground">
                  <Layers className="h-12 w-12 opacity-50" />
                  <p className="font-medium">Drawing canvas</p>
                  <p className="text-sm">
                    Choose a drawing above, or upload one on the{" "}
                    <Link href={dashboardHrefForProject(activeProjectId)} className="text-primary hover:underline">
                      Dashboard
                    </Link>
                    .
                  </p>
                </div>
              ) : masterWorkspaceQuery.isPending ? (
                <div className="flex min-h-[320px] items-center justify-center gap-2 text-muted-foreground">
                  <Loader2 className="h-8 w-8 animate-spin" />
                  <span className="text-sm">Loading drawing…</span>
                </div>
              ) : masterWorkspaceQuery.isError ? (
                <ErrorState
                  title="Could not load drawing"
                  error={masterWorkspaceQuery.error}
                  fallback="Check the network tab or try another drawing."
                />
              ) : (
                <DrawingComparisonWorkspace
                  projectId={selectedProjectId}
                  masterDrawing={masterWorkspaceQuery.data ?? null}
                  selectedInspectionRunId={selectedInspectionRunId}
                  inspectionHighlightEnabled={runBelongsToOpenDrawing}
                  inspectionLabel={
                    selectedRun?.procore_inspection_id
                      ? `Inspection ${selectedRun.procore_inspection_id}`
                      : selectedInspectionRunId != null
                        ? `Inspection run #${selectedInspectionRunId}`
                        : null
                  }
                  overlays={overlays}
                  overlaysLoading={overlaysLoading}
                  focusedOverlayId={overlayIdFromUrlRaw ?? null}
                  onOverlayClick={handleOverlayClick}
                  regionSummary={regionSummaryQuery.data ?? []}
                  showInspectableAreas={false}
                  onRegionClick={handleRegionClick}
                  canvasTool={selectedTool}
                  fitToken={fitToken}
                  touchInspection
                />
              )}
              </div>

              {regionIdFromUrlRaw ? (
                <p className="text-sm text-muted-foreground" data-testid="objects-focused-region">
                  Focused region: {regionIdFromUrlRaw}
                </p>
              ) : null}

              {overlaysFailed ? (
                <ErrorState
                  title="Could not load inspection overlays"
                  error={overlaysError}
                  fallback="Try refreshing, or check the Inspections tab for upload status."
                />
              ) : null}

              {selectedInspectionRunId != null &&
              selectedRun != null &&
              selectedMasterDrawingId != null &&
              !runBelongsToOpenDrawing ? (
                <div
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950"
                  data-testid="objects-run-other-drawing-banner"
                >
                  <p>
                    This inspection belongs to another drawing. Highlights stay hidden until you
                    open that sheet.
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    data-testid="objects-open-run-drawing"
                    onClick={() => {
                      handleChooseDrawing(Number(selectedRun.master_drawing_id));
                    }}
                  >
                    Open inspection drawing
                  </Button>
                </div>
              ) : null}

              {selectedMasterDrawingId != null ? (
                <p className="text-sm text-muted-foreground" data-testid="touch-inspection-hint">
                  {runBelongsToOpenDrawing
                    ? "Highlight is off until you pick a color. Drag across the sheet, then save. Saved color marks that area as inspected."
                    : "Select an inspection for this drawing before highlighting."}
                </p>
              ) : null}
            </div>

            {selectedProjectId != null ? (
              <p className="text-sm text-muted-foreground" data-testid="objects-inspections-page-hint">
                Add and review inspections on the{" "}
                <Link
                  href="/inspections"
                  className="text-primary hover:underline"
                >
                  Inspections
                </Link>{" "}
                page.
              </p>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {/* Object Statistics */}
      {objectStats && Object.keys(objectStats).length > 0 && (
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-4">
          {Object.entries(objectStats).slice(0, 6).map(([type, stats]) => (
            <Card key={type}>
              <CardContent className="p-4">
                <p className="text-sm font-medium text-muted-foreground capitalize">{type}s</p>
                <p className="text-2xl font-bold">{stats.total}</p>
                <div className="flex items-center gap-1 mt-2">
                  {Object.entries(stats.byStatus).slice(0, 3).map(([status, count]) => (
                    <Tooltip key={status}>
                      <TooltipTrigger asChild>
                        <div 
                          className={`h-1.5 rounded-full ${statusConfig[status as ObjectStatus]?.color || 'bg-foreground/30'}`}
                          style={{ width: `${(count / stats.total) * 100}%`, minWidth: '4px' }}
                        />
                      </TooltipTrigger>
                      <TooltipContent>
                        <p className="text-xs">{statusConfig[status as ObjectStatus]?.label}: {count}</p>
                      </TooltipContent>
                    </Tooltip>
                  ))}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Filters */}
      <Card>
        <CardContent className="p-4">
          <div className="flex flex-col sm:flex-row gap-4">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
              <Input
                placeholder="Search by object ID or type..."
                className="pl-9"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                data-testid="input-search-objects"
              />
            </div>
            <Select value={statusFilter} onValueChange={setStatusFilter}>
              <SelectTrigger className="w-full sm:w-56" data-testid="select-status-filter">
                <Filter className="w-4 h-4 mr-2" />
                <SelectValue placeholder="Filter by status" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Statuses</SelectItem>
                {Object.entries(statusConfig).map(([key, config]) => (
                  <SelectItem key={key} value={key}>{config.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </CardContent>
      </Card>

      {/* Objects List/Grid */}
      {objectsError ? (
        <ErrorState
          title="Could not load objects"
          error={objectsError}
          fallback="Failed to load objects."
        />
      ) : isLoading ? (
        <div className={viewMode === "grid" 
          ? "grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4"
          : "space-y-2"
        }>
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <Card key={i}>
              <CardContent className="p-4">
                <Skeleton className="h-5 w-32 mb-2" />
                <Skeleton className="h-4 w-24 mb-2" />
                <Skeleton className="h-6 w-28" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : filteredObjects && filteredObjects.length > 0 ? (
        viewMode === "grid" ? (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {filteredObjects.map((obj) => (
              <Card 
                key={obj.id}
                className="cursor-pointer hover-elevate active-elevate-2"
                data-testid={`card-object-${obj.id}`}
              >
                <CardContent className="p-4">
                  <div className="flex items-start justify-between gap-2 mb-3">
                    <div className={`w-3 h-3 rounded-full ${statusConfig[obj.status]?.color}`} />
                    <Badge variant="secondary" className="text-xs capitalize">
                      {obj.objectType}
                    </Badge>
                  </div>
                  
                  <h3 className="font-mono font-semibold">{obj.objectId}</h3>
                  <p className="text-sm text-muted-foreground mt-1">
                    {statusConfig[obj.status]?.label}
                  </p>
                  
                  {Object.keys(obj.metadata).length > 0 && (
                    <div className="flex flex-wrap gap-1 mt-3">
                      {Object.entries(obj.metadata).slice(0, 2).map(([key, value]) => (
                        <span 
                          key={key}
                          className="text-xs px-2 py-0.5 rounded bg-muted text-muted-foreground"
                        >
                          {key}: {value}
                        </span>
                      ))}
                    </div>
                  )}
                  
                  <div className="flex items-center gap-2 mt-4 pt-3 border-t">
                    {obj.linkedSubmittalId && (
                      <span className="text-xs text-muted-foreground">
                        Submittal linked
                      </span>
                    )}
                    {obj.linkedInspectionId && (
                      <span className="text-xs text-muted-foreground">
                        Inspection linked
                      </span>
                    )}
                    <Button variant="ghost" size="sm" className="ml-auto">
                      <Eye className="w-4 h-4 mr-1" />
                      View
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        ) : (
          <Card>
            <CardContent className="p-0">
              <div className="divide-y">
                {filteredObjects.map((obj) => (
                  <div 
                    key={obj.id}
                    className="flex items-center gap-4 p-4 hover-elevate cursor-pointer"
                    data-testid={`row-object-${obj.id}`}
                  >
                    <div className={`w-3 h-3 rounded-full ${statusConfig[obj.status]?.color}`} />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono font-medium">{obj.objectId}</span>
                        <Badge variant="secondary" className="text-xs capitalize">
                          {obj.objectType}
                        </Badge>
                      </div>
                      <p className="text-sm text-muted-foreground">
                        {statusConfig[obj.status]?.label}
                      </p>
                    </div>
                    <Button variant="ghost" size="icon">
                      <Eye className="w-4 h-4" />
                    </Button>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        )
      ) : (
        <Card>
          <CardContent className="text-center py-12 text-muted-foreground" data-testid="objects-empty-state">
            <Layers className="w-12 h-12 mx-auto mb-4 opacity-50" />
            <p className="text-lg font-medium">
              {statusFilter !== "all"
                ? `No items with status "${statusConfig[statusFilter as ObjectStatus]?.label ?? statusFilter}"`
                : "No objects found"}
            </p>
            <p className="text-sm">
              {searchQuery || statusFilter !== "all"
                ? "Try adjusting your search or selecting another status"
                : "Upload a drawing for AI to recognize objects"}
            </p>
          </CardContent>
        </Card>
      )}

      {/* Status Legend (clickable quick filters) */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-sm font-medium">Status Legend</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status">
            <button
              type="button"
              data-testid="status-legend-all"
              aria-pressed={statusFilter === "all"}
              onClick={() => setStatusFilter("all")}
              className={`flex items-center gap-2 rounded-full border px-3 py-1 text-sm transition ${
                statusFilter === "all"
                  ? "border-primary bg-primary/10 font-medium text-foreground"
                  : "border-border text-muted-foreground hover:bg-muted"
              }`}
            >
              All Statuses
            </button>
            {Object.entries(statusConfig).map(([key, config]) => {
              const active = statusFilter === key;
              return (
                <button
                  key={key}
                  type="button"
                  data-testid={`status-legend-${key}`}
                  aria-pressed={active}
                  onClick={() => setStatusFilter(active ? "all" : key)}
                  className={`flex items-center gap-2 rounded-full border px-3 py-1 text-sm transition ${
                    active
                      ? "border-primary bg-primary/10 font-medium text-foreground"
                      : "border-border text-muted-foreground hover:bg-muted"
                  }`}
                >
                  <span className={`w-3 h-3 rounded-full ${config.color}`} />
                  <span>{config.label}</span>
                </button>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {selectedProjectId != null ? (
        <UploadDrawingModal
          open={uploadDialogOpen}
          onOpenChange={setUploadDialogOpen}
          projectId={selectedProjectId}
          title="Add drawing"
          description="Select a PDF or image. It will open in the viewer, and previous drawings remain selectable from the dropdown."
          onUploadSuccess={async (drawing) => {
            await Promise.all([
              queryClient.invalidateQueries({
                queryKey: ["drawing-catalog", selectedProjectId],
              }),
              queryClient.invalidateQueries({
                queryKey: ["project-drawings", selectedProjectId],
              }),
            ]);
            handleChooseDrawing(drawing.id);
          }}
        />
      ) : null}

      {selectedProjectId != null && selectedMasterDrawingId != null ? (
        <DeleteDrawingDialog
          projectId={selectedProjectId}
          drawing={{
            id: selectedMasterDrawingId,
            name:
              masterDrawingName ??
              masterWorkspaceQuery.data?.name ??
              `Drawing ${selectedMasterDrawingId}`,
          }}
          open={deleteDialogOpen}
          onOpenChange={setDeleteDialogOpen}
          onDeleteSuccess={(deletedId) => {
            queryClient.removeQueries({
              queryKey: ["objects-workspace-drawing", selectedProjectId, deletedId],
            });
            setDrawing(String(selectedProjectId), null);
          }}
        />
      ) : null}
    </div>
  );
}
