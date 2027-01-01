import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";

import DrawingOverlayLayer from "@/components/drawing-workspace/drawing_overlay_layer";
import { DrawingRegionLayer } from "@/components/drawing-workspace/drawing_region_layer";
import { InspectionHighlightBanner } from "@/components/drawing-workspace/inspection_highlight_banner";
import { InspectionHighlightSaveModal } from "@/components/drawing-workspace/inspection_highlight_save_modal";
import { InspectionHighlightToolbar } from "@/components/drawing-workspace/inspection_highlight_toolbar";
import { RegionHoverTooltip } from "@/components/drawing-workspace/region_hover_tooltip";
import { TouchHighlightLayer, type HighlightStroke } from "@/components/drawing-workspace/touch_highlight_layer";
import { InspectionTypeFilter } from "@/components/InspectionTypeFilter";
import { MarkupLayer } from "@/components/MarkupLayer";
import PanZoomContainer from "@/components/drawing-workspace/pan_zoom_container";
import WorkspaceEmptyState from "@/components/drawing-workspace/workspace_empty_state";
import { useDrawingMarkups } from "@/hooks/useDrawingMarkups";
import { toast } from "@/hooks/use-toast";
import { getErrorMessage } from "@/lib/errors";
import { useDrawingOverlays } from "@/hooks/use-inspection-runs";
import { useResizeObserver } from "@/hooks/use_resize_observer";
import { toOverlayRegions } from "@/lib/drawing-overlays/inspection_overlay";
import type { RenderableRegion } from "@/lib/drawing-regions/region_display";
import type { RegionInspectionSummaryEntry } from "@/lib/drawing-regions/types";
import {
  DEFAULT_HIGHLIGHT_THICKNESS,
  HIGHLIGHT_COLORS,
  type HighlightThickness,
  erasePolylineAlongPath,
  erasePolylineAtPoint,
  formatInspectionHighlightLabel,
  isInspectionHighlightMarkup,
  parseInspectionHighlightLabel,
  type InspectionHighlightMetadata,
} from "@/lib/inspection_highlight";
import {
  isSafeHttpUrl,
  listDrawingDiscrepancies,
  listDrawingInspectionLinks,
  listProjectDiscrepancies,
  resolveDiscrepancy,
  triggerProcoreInspectionSync,
} from "@/lib/api/procore_inspection_links";
import { VocabCategory, VOCABULARY } from "@shared/inspection_vocabulary";
import type { DrawingOverlay } from "@shared/schema";
import type { MarkupTool, Pt } from "@/types/drawing_markup";
import type { DrawingWorkspaceDrawing } from "@/types/drawing_workspace";

import { apiUrl } from "@/lib/api/base_url";
import { useAuthenticatedSrc } from "@/hooks/use_authenticated_src";

const INSPECTION_TYPES = VOCABULARY[VocabCategory.InspectionType];
const INSPECTION_STATUSES = VOCABULARY[VocabCategory.InspectionStatus];
const MARKUP_TOOLS: MarkupTool[] = ["select", "polyline", "cloud", "arrow", "rect", "text"];

/** True when `fileUrl` is the raw upload route (PDF/image bytes), not a rendered page PNG. */
function legacyMasterUsesPdfEmbed(drawing: DrawingWorkspaceDrawing): boolean {
  const file = drawing.fileUrl.toLowerCase();
  if (file.includes("/pages/") && file.includes("/image")) return false;
  if (file.includes("/file")) return true;
  const source = (drawing.sourceFileUrl ?? "").toLowerCase();
  if (source.includes("/file")) return true;
  return drawing.name.toLowerCase().endsWith(".pdf");
}

function messageForDrawingImageLoadFailure(relativeUrl: string): string {
  const u = relativeUrl.toLowerCase();
  if (u.includes("/file") && !u.includes("/pages/")) {
    return "Could not display the drawing as an image. The URL points at the original upload (often PDF). Run the render worker until page PNGs exist, then reload.";
  }
  return "Failed to load drawing image.";
}

type Props = {
  drawing: DrawingWorkspaceDrawing | null;
  projectId?: number | null;
  /** When set, overlays are limited to this inspection run (e.g. Objects `?run=`). */
  inspectionRunId?: number | null;
  /** Canonical drawing-page inspection type. Required to highlight or erase. */
  drawingInspectionType?: string | null;
  /** True when highlighting is allowed for the open drawing. */
  inspectionHighlightEnabled?: boolean;
  inspectionLabel?: string | null;
  /** When provided, skips internal overlay fetch (parent owns the query). */
  overlays?: DrawingOverlay[];
  /** Loading state when `overlays` is supplied by the parent. */
  overlaysLoading?: boolean;
  /** Highlight one overlay by id (`?overlay=` on Objects). */
  focusedOverlayId?: string | null;
  /** Diff SVG: only unresolved / "changed" regions. */
  overlayShowChangesOnly?: boolean;
  /** Diff SVG: color by passed/failed/changed; when false, use a single highlight tone. */
  overlayShowInspectionStatuses?: boolean;
  /** PR4: backend region summary — bold inspected regions + optional faint setup outlines. */
  regionSummary?: RegionInspectionSummaryEntry[];
  showInspectableAreas?: boolean;
  onRegionHoverChange?: (region: RenderableRegion | null) => void;
  onRegionClick?: (region: RenderableRegion) => void;
  /** Optional overlay click handler (wired from DrawingComparisonWorkspace). */
  onOverlayClick?: (overlay: DrawingOverlay) => void;
  /** Name stored as created_by. Sent as X-Procore-User. */
  userName?: string;
  /** Objects canvas tool. Pan forces sheet dragging even while a markup tool is active. */
  canvasTool?: "select" | "pan" | "zoom";
  /** Increment to fit the master sheet in the viewport. */
  fitToken?: number;
  /**
   * Field inspection on a touch screen: the user paints the sheet with a finger
   * and saves the stroke as an inspected area. Automatic match overlays stay off.
   */
  touchInspection?: boolean;
  /** Controls shown in the viewer frame header, including full view. */
  frameActions?: ReactNode;
};

export default function DrawingViewer({
  drawing,
  projectId: projectIdProp,
  inspectionRunId = null,
  drawingInspectionType = null,
  inspectionHighlightEnabled,
  inspectionLabel = null,
  overlays: overlaysProp,
  overlaysLoading: overlaysLoadingProp,
  focusedOverlayId = null,
  overlayShowChangesOnly = false,
  overlayShowInspectionStatuses = true,
  regionSummary = [],
  showInspectableAreas = false,
  onRegionHoverChange,
  onRegionClick,
  userName,
  canvasTool = "select",
  fitToken = 0,
  touchInspection = false,
  frameActions,
}: Props) {
  const layoutRef = useRef<HTMLDivElement | null>(null);
  const layoutSize = useResizeObserver(layoutRef);
  const masterImgRef = useRef<HTMLImageElement | null>(null);

  const [fullScreen, setFullScreen] = useState(false);
  const seenFitToken = useRef(fitToken);
  useEffect(() => {
    if (fitToken === seenFitToken.current) return;
    seenFitToken.current = fitToken;
    setFullScreen(true);
  }, [fitToken]);
  const [imageLoaded, setImageLoaded] = useState(false);
  const [imageError, setImageError] = useState<string | null>(null);
  const [hoveredRegion, setHoveredRegion] = useState<RenderableRegion | null>(null);
  const [cursorPosition, setCursorPosition] = useState<{ x: number; y: number } | null>(null);
  const page = drawing != null && drawing.activePage >= 1 ? drawing.activePage : 1;
  const highlightEnabled =
    inspectionHighlightEnabled ?? Boolean(drawingInspectionType);
  const { markups, summary, error: markupError, create, createMany, update, replacePieces, remove } = useDrawingMarkups(
    drawing?.id ?? null,
    page,
    {
      userName,
      inspectionRunId:
        touchInspection && !drawingInspectionType ? inspectionRunId : null,
      inspectionType: touchInspection ? drawingInspectionType : null,
    },
  );
  const [tool, setTool] = useState<MarkupTool>("select");
  const [highlightArmed, setHighlightArmed] = useState(false);
  const [erasingHighlight, setErasingHighlight] = useState(false);
  const [highlightColor, setHighlightColor] = useState<string>(HIGHLIGHT_COLORS[0].value);
  const [highlightThickness, setHighlightThickness] = useState<HighlightThickness>(
    DEFAULT_HIGHLIGHT_THICKNESS,
  );
  const [draftStrokes, setDraftStrokes] = useState<HighlightStroke[]>([]);
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [viewportSize, setViewportSize] = useState<{ width: number; height: number } | null>(null);
  const [naturalSize, setNaturalSize] = useState<{ width: number; height: number } | null>(null);

  useEffect(() => {
    if (!fullScreen) {
      setHighlightArmed(false);
      setErasingHighlight(false);
    }
  }, [fullScreen]);

  useEffect(() => {
    setNaturalSize(
      drawing?.widthPx && drawing?.heightPx
        ? { width: drawing.widthPx, height: drawing.heightPx }
        : null,
    );
  }, [drawing?.id, drawing?.widthPx, drawing?.heightPx]);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setViewportSize({ width: rect.width, height: rect.height });
      }
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, [drawing?.id]);

  const fittedSize = useMemo(() => {
    if (fullScreen || !viewportSize || !naturalSize) return null;
    if (naturalSize.width <= 0 || naturalSize.height <= 0) return null;
    const availW = Math.max(160, viewportSize.width - 32);
    // Reserve space for the top zoom bar and highlight toolbar inside the viewer card.
    const toolbarReserve = touchInspection ? 156 : 56;
    const availH = Math.max(200, viewportSize.height - toolbarReserve);
    const imgAspect = naturalSize.width / naturalSize.height;
    const boxAspect = availW / availH;
    if (imgAspect >= boxAspect) {
      return { width: Math.floor(availW), height: Math.floor(availW / imgAspect) };
    }
    return { width: Math.floor(availH * imgAspect), height: Math.floor(availH) };
  }, [fullScreen, viewportSize, naturalSize, touchInspection]);
  const [savingHighlight, setSavingHighlight] = useState(false);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  useEffect(() => {
    setDraftStrokes([]);
    setHighlightArmed(false);
    setErasingHighlight(false);
    setSaveModalOpen(false);
    setSaveError(null);
  }, [drawing?.id, inspectionRunId, drawingInspectionType]);
  const [eraseError, setEraseError] = useState<string | null>(null);
  const [selectedHighlightId, setSelectedHighlightId] = useState<string | null>(null);
  const [syncingProcore, setSyncingProcore] = useState(false);
  const [procoreSyncError, setProcoreSyncError] = useState<string | null>(null);
  const draftSeq = useRef(0);
  const [inspectionType, setInspectionType] = useState(INSPECTION_TYPES[0] ?? "");
  const [markupStatus, setMarkupStatus] = useState("Open");
  const [selectedTypes, setSelectedTypes] = useState<Set<string> | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const allTypes = useMemo(
    () => new Set((Array.isArray(summary) ? summary : []).map((row) => row.inspection_type ?? "")),
    [summary],
  );
  const visibleTypes = selectedTypes ?? allTypes;
  const safeMarkups = Array.isArray(markups) ? markups : [];
  const selectedMarkup = safeMarkups.find((markup) => markup.id === selectedId) ?? null;

  useEffect(() => {
    if (selectedId != null && !safeMarkups.some((markup) => markup.id === selectedId)) {
      setSelectedId(null);
    }
  }, [safeMarkups, selectedId]);

  const inspectedMarks = useMemo(
    () => safeMarkups.filter((markup) => isInspectionHighlightMarkup(markup)),
    [safeMarkups],
  );

  const inspectionLinksQuery = useQuery({
    queryKey: ["drawing-inspection-links", drawing?.id ?? null],
    queryFn: () => listDrawingInspectionLinks(drawing!.id),
    enabled: Boolean(touchInspection && drawing?.id != null),
    staleTime: 30_000,
  });

  const activeProjectId = projectIdProp ?? drawing?.projectId ?? null;

  const drawingDiscrepanciesQuery = useQuery({
    queryKey: ["drawing-discrepancies", drawing?.id ?? null],
    queryFn: () => listDrawingDiscrepancies(drawing!.id),
    enabled: Boolean(touchInspection && drawing?.id != null),
    staleTime: 30_000,
  });

  const projectDiscrepanciesQuery = useQuery({
    queryKey: ["project-discrepancies", activeProjectId],
    queryFn: () => listProjectDiscrepancies(activeProjectId!),
    enabled: Boolean(touchInspection && activeProjectId != null),
    staleTime: 30_000,
  });

  const inspectionLinks = Array.isArray(inspectionLinksQuery.data)
    ? inspectionLinksQuery.data
    : [];

  const drawingDiscrepancies = Array.isArray(drawingDiscrepanciesQuery.data)
    ? drawingDiscrepanciesQuery.data
    : [];

  const missingAsBuiltDiscrepancies = useMemo(() => {
    const items = Array.isArray(projectDiscrepanciesQuery.data)
      ? projectDiscrepanciesQuery.data
      : [];
    return items.filter(
      (item) => item.discrepancyType === "missing_asbuilt" && item.status === "open",
    );
  }, [projectDiscrepanciesQuery.data]);

  const handleDismissDiscrepancy = useCallback(
    async (discrepancyId: number) => {
      try {
        await resolveDiscrepancy(discrepancyId);
        await Promise.all([
          drawingDiscrepanciesQuery.refetch(),
          projectDiscrepanciesQuery.refetch(),
        ]);
      } catch (err) {
        toast({
          title: "Could not dismiss alert",
          description: getErrorMessage(err, "Please try again."),
          variant: "destructive",
        });
      }
    },
    [drawingDiscrepanciesQuery, projectDiscrepanciesQuery],
  );

  const selectedHighlightMarkup = useMemo(
    () =>
      selectedHighlightId == null
        ? null
        : inspectedMarks.find((markup) => String(markup.id) === selectedHighlightId) ?? null,
    [inspectedMarks, selectedHighlightId],
  );

  const selectedHighlightDiscrepancies = useMemo(() => {
    if (!selectedHighlightMarkup) return [];
    return drawingDiscrepancies.filter(
      (item) => item.markupId === selectedHighlightMarkup.id && item.status === "open",
    );
  }, [drawingDiscrepancies, selectedHighlightMarkup]);

  const selectedHighlightProcoreLink = useMemo(() => {
    if (!selectedHighlightMarkup) return null;
    const byMarkup = inspectionLinks.find(
      (link) => link.markupId === selectedHighlightMarkup.id,
    );
    if (byMarkup) return byMarkup;
    const parsed = parseInspectionHighlightLabel(selectedHighlightMarkup.label);
    if (!parsed?.inspectionNumber) return null;
    const target = parsed.inspectionNumber.trim().toLowerCase();
    return (
      inspectionLinks.find(
        (link) => link.appInspectionNumber.trim().toLowerCase() === target,
      ) ?? null
    );
  }, [inspectionLinks, selectedHighlightMarkup]);

  const handleSyncProcore = useCallback(async () => {
    if (syncingProcore) return;
    setSyncingProcore(true);
    setProcoreSyncError(null);
    try {
      await triggerProcoreInspectionSync({
        projectId: projectIdProp ?? drawing?.projectId ?? null,
      });
      await Promise.all([
        inspectionLinksQuery.refetch(),
        drawingDiscrepanciesQuery.refetch(),
        projectDiscrepanciesQuery.refetch(),
      ]);
    } catch (err) {
      setProcoreSyncError(
        getErrorMessage(err, "Failed to sync Procore inspections."),
      );
    } finally {
      setSyncingProcore(false);
    }
  }, [
    drawing?.projectId,
    drawingDiscrepanciesQuery,
    inspectionLinksQuery,
    projectIdProp,
    syncingProcore,
  ]);

  useEffect(() => {
    if (selectedHighlightId != null && !selectedHighlightMarkup) {
      setSelectedHighlightId(null);
    }
  }, [selectedHighlightId, selectedHighlightMarkup]);
  const sheetMarkups = touchInspection
    ? safeMarkups.filter((markup) => !isInspectionHighlightMarkup(markup))
    : safeMarkups;
  const savedHighlights: HighlightStroke[] = inspectedMarks.map((markup) => ({
    id: String(markup.id),
    color: markup.color ?? highlightColor,
    points: markup.points,
  }));

  const addHighlightStroke = useCallback((points: Pt[]) => {
    draftSeq.current += 1;
    setEraseError(null);
    setDraftStrokes((current) => [
      ...current,
      {
        id: `draft-${draftSeq.current}`,
        color: highlightColor,
        points,
        strokeWidth: highlightThickness,
      },
    ]);
  }, [highlightColor, highlightThickness]);

  const eraseDraftAtPoint = useCallback((point: Pt) => {
    setEraseError(null);
    setDraftStrokes((current) => {
      let anyChanged = false;
      const next: HighlightStroke[] = [];
      for (const stroke of current) {
        const res = erasePolylineAtPoint(stroke.points, point);
        if (!res.changed) {
          next.push(stroke);
          continue;
        }
        anyChanged = true;
        for (const piece of res.remaining) {
          draftSeq.current += 1;
          next.push({
            id: `draft-${draftSeq.current}`,
            color: stroke.color,
            points: piece,
            strokeWidth: stroke.strokeWidth,
          });
        }
      }
      return anyChanged ? next : current;
    });
  }, []);

  const eraseSavedAlongPath = useCallback(
    async (eraserPath: Pt[]) => {
      if (eraserPath.length === 0) return;
      setEraseError(null);
      try {
        for (const markup of inspectedMarks) {
          if (markup.inspectionLayerId == null) continue;
          const res = erasePolylineAlongPath(markup.points, eraserPath);
          if (!res.changed) continue;
          if (res.remaining.length === 0) {
            const removed = await remove(markup.id);
            if (removed === null) {
              throw new Error("Could not erase the saved highlight. Please try again.");
            }
          } else {
            const replaced = await replacePieces(markup.id, res.remaining);
            if (replaced === null) {
              throw new Error("Could not erase the saved highlight. Please try again.");
            }
          }
        }
      } catch (err) {
        const message =
          getErrorMessage(err, "Could not erase the saved highlight.");
        setEraseError(message);
        toast({
          title: "Erase failed",
          description: message,
          variant: "destructive",
        });
      }
    },
    [inspectedMarks, remove, replacePieces],
  );

  const saveHighlights = useCallback(
    async (metadata: InspectionHighlightMetadata): Promise<boolean> => {
      if (draftStrokes.length === 0 || savingHighlight || !highlightEnabled || !drawingInspectionType) return false;
      setSavingHighlight(true);
      setSaveError(null);
      toast({
        title: "Saving inspection",
        description: "You can keep using the site while this finishes.",
      });
      const total = draftStrokes.length;
      const label = formatInspectionHighlightLabel({
        inspectionNumber: metadata.inspectionNumber,
        notes: metadata.notes,
      });
      try {
        const made = await createMany(
          draftStrokes.map((stroke) => ({
            page,
            kind: "polyline" as const,
            points: stroke.points,
            label,
            status: metadata.result,
            color: stroke.color,
            inspectionType: drawingInspectionType,
            inspectionRunId,
            isInspectionHighlight: true,
          })),
        );
        if (!made || made.length !== total) {
          setSaveError("Could not save the highlight. Please check your connection and try again.");
          return false;
        }
        setDraftStrokes([]);
        setHighlightArmed(false);
        setErasingHighlight(false);
        void inspectionLinksQuery.refetch();
        void drawingDiscrepanciesQuery.refetch();
        toast({
          title: "Inspection saved",
          description: `Inspection #${metadata.inspectionNumber} (${metadata.result}) saved on the master drawing.`,
        });
        return true;
      } catch (err) {
        const message =
          getErrorMessage(
            err,
            "Could not save the highlight. Please check your connection and try again.",
          );
        setSaveError(message);
        toast({
          title: "Save failed",
          description: message,
          variant: "destructive",
        });
        return false;
      } finally {
        setSavingHighlight(false);
      }
    },
    [createMany, draftStrokes, drawingDiscrepanciesQuery, drawingInspectionType, highlightEnabled, inspectionLinksQuery, inspectionRunId, page, savingHighlight],
  );

  const resolvedProjectId = projectIdProp ?? drawing?.projectId ?? null;
  const projectIdStr =
    resolvedProjectId != null && Number.isFinite(resolvedProjectId)
      ? String(resolvedProjectId)
      : null;
  const drawingIdStr =
    drawing?.id != null && Number.isFinite(drawing.id) ? String(drawing.id) : null;

  const overlaysControlled = overlaysProp !== undefined;

  const { data: fetchedOverlays = [], isLoading: fetchedOverlaysLoading } =
    useDrawingOverlays({
      projectId: projectIdStr ?? undefined,
      drawingId: drawingIdStr ?? undefined,
      runId: inspectionRunId != null ? String(inspectionRunId) : null,
      enabled: !overlaysControlled,
    });

  const overlaysRaw = overlaysControlled ? overlaysProp : fetchedOverlays;
  const overlays = Array.isArray(overlaysRaw) ? overlaysRaw : [];
  const overlaysLoading = overlaysControlled
    ? (overlaysLoadingProp ?? false)
    : fetchedOverlaysLoading;

  const regions = useMemo(() => toOverlayRegions(overlays), [overlays]);

  const visibleRegions = useMemo(() => {
    const summaryRows = Array.isArray(regionSummary) ? regionSummary : [];
    const inspectedRegionIds = new Set(
      summaryRows.filter((entry) => entry.state === "inspected").map((entry) => entry.regionId),
    );
    return regions.filter(
      (region) =>
        region.linkedRegionId == null || !inspectedRegionIds.has(region.linkedRegionId),
    );
  }, [regions, regionSummary]);

  const handleRegionHoverChange = useCallback(
    (region: RenderableRegion | null, position?: { x: number; y: number }) => {
      setHoveredRegion(region);
      if (position) {
        setCursorPosition(position);
      } else if (!region) {
        setCursorPosition(null);
      }
      onRegionHoverChange?.(region);
    },
    [onRegionHoverChange],
  );

  const masterSrcRaw = drawing?.fileUrl ? apiUrl(drawing.fileUrl) : null;
  const masterSrc = useAuthenticatedSrc(masterSrcRaw);

  useEffect(() => {
    setImageLoaded(false);
    setImageError(null);
  }, [masterSrcRaw]);

  useLayoutEffect(() => {
    const img = masterImgRef.current;
    if (!img || !masterSrcRaw) return;
    if (img.complete && img.naturalWidth > 0) {
      setImageLoaded(true);
    }
  }, [masterSrcRaw]);

  const canRenderOverlay = useMemo(() => {
    return (
      !overlaysLoading &&
      imageLoaded &&
      layoutSize.width > 0 &&
      layoutSize.height > 0
    );
  }, [overlaysLoading, imageLoaded, layoutSize.width, layoutSize.height]);

  const onMasterLoad = useCallback(() => {
    setImageLoaded(true);
    const img = masterImgRef.current;
    if (img && img.naturalWidth > 0 && img.naturalHeight > 0) {
      setNaturalSize({ width: img.naturalWidth, height: img.naturalHeight });
    }
  }, []);

  if (!drawing) {
    return (
      <WorkspaceEmptyState
        title="No drawing available"
        description="The workspace could not load the master drawing."
      />
    );
  }

  const status = (drawing.processingStatus ?? "pending").toLowerCase();

  if (status === "failed") {
    return (
      <div className="flex min-h-[70vh] w-full flex-1 flex-col overflow-hidden rounded-xl border bg-white">
        <div className="border-b px-5 py-4">
          <h2 className="text-lg font-semibold text-slate-900">{drawing.name}</h2>
          <p className="text-sm text-slate-500">Drawing #{drawing.id}</p>
        </div>
        <div className="flex flex-1 flex-col items-center justify-center gap-4 p-8">
          <div className="rounded-md border border-red-200 bg-red-50 p-6 text-sm text-red-800">
            <div className="font-medium">Rendering failed</div>
            <div className="mt-2 text-red-700/90">
              {drawing.processingError || "The drawing could not be rendered."}
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (status === "pending" || status === "processing") {
    return (
      <div className="flex min-h-[70vh] w-full flex-1 flex-col overflow-hidden rounded-xl border bg-white">
        <div className="border-b px-5 py-4">
          <h2 className="text-lg font-semibold text-slate-900">{drawing.name}</h2>
          <p className="text-sm text-slate-500">
            Drawing #{drawing.id}
            {status === "processing" ? " • Rendering…" : " • Queued for rendering"}
          </p>
        </div>
        <div className="flex flex-1 flex-col items-center justify-center gap-4 p-8">
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-muted border-t-primary" />
          <p className="text-sm text-slate-500">
            {status === "processing"
              ? "Rendering drawing pages…"
              : "Waiting for render to start…"}
          </p>
        </div>
      </div>
    );
  }

  if (!drawing.fileUrl) {
    return (
      <WorkspaceEmptyState
        title="Drawing file unavailable"
        description="The drawing exists, but its file URL is missing."
      />
    );
  }

  const legacyPdfEmbed = legacyMasterUsesPdfEmbed(drawing);
  const claimDrawPointer = (event: ReactPointerEvent) => {
    const middleButton = event.button === 1 || (event.buttons & 4) === 4;
    if (tool === "select" || canvasTool === "pan" || middleButton) return;
    event.stopPropagation();
  };

  const activeHighlightError = eraseError ?? (markupError ? getErrorMessage(markupError, "Could not load markups.") : null);

  const renderHighlightDetails = (variant: "banner" | "card") =>
    selectedHighlightMarkup ? (
      <InspectionHighlightBanner
        variant={variant}
        markup={selectedHighlightMarkup}
        procoreLink={selectedHighlightProcoreLink}
        discrepancies={selectedHighlightDiscrepancies}
        onDismissDiscrepancy={(id) => {
          void handleDismissDiscrepancy(id);
        }}
        syncingProcore={syncingProcore}
        procoreSyncError={procoreSyncError}
        onSyncProcore={() => {
          void handleSyncProcore();
        }}
        onClose={() => {
          setSelectedHighlightId(null);
          setProcoreSyncError(null);
        }}
      />
    ) : null;

  const highlightCardOverlay =
    touchInspection && !legacyPdfEmbed ? renderHighlightDetails("card") : null;

  const touchToolbar =
    touchInspection && !legacyPdfEmbed ? (
      <>
        <InspectionHighlightToolbar
          armed={highlightArmed}
          erasing={erasingHighlight}
          color={highlightColor}
          thickness={highlightThickness}
          fullScreen={fullScreen}
          inspectionSelected={highlightEnabled}
          unsavedCount={draftStrokes.length}
          hasAnyHighlights={draftStrokes.length > 0 || savedHighlights.length > 0}
          saving={savingHighlight}
          onToggleArmed={() => {
            if (!fullScreen || !highlightEnabled) return;
            setErasingHighlight(false);
            setHighlightArmed((armed) => !armed);
          }}
          onToggleErasing={() => {
            if (!fullScreen || !highlightEnabled) return;
            setHighlightArmed(false);
            setErasingHighlight((erasing) => !erasing);
          }}
          onColor={(next) => {
            if (!fullScreen || !highlightEnabled) return;
            setHighlightColor(next);
            setErasingHighlight(false);
            setHighlightArmed(true);
          }}
          onThickness={(next) => {
            if (!fullScreen || !highlightEnabled) return;
            setHighlightThickness(next);
          }}
          onUndo={() => setDraftStrokes((current) => current.slice(0, -1))}
          onSave={() => {
            setSaveError(null);
            setSaveModalOpen(true);
          }}
        />
        {missingAsBuiltDiscrepancies.length > 0 ? (
          <div
            data-testid="missing-asbuilt-alerts"
            className="space-y-1 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-950"
          >
            {missingAsBuiltDiscrepancies.slice(0, 3).map((item) => (
              <div
                key={item.id}
                role="alert"
                data-testid={`missing-asbuilt-alert-${item.id}`}
                className="flex flex-wrap items-center justify-between gap-2"
              >
                <div className="min-w-0 flex-1">
                  <span className="font-semibold">{item.title}: </span>
                  <span>{item.details}</span>
                </div>
                <div className="flex items-center gap-2">
                  {isSafeHttpUrl(item.procoreUrl) ? (
                    <a
                      href={item.procoreUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium underline"
                    >
                      Procore view
                    </a>
                  ) : null}
                  <button
                    type="button"
                    data-testid={`dismiss-missing-asbuilt-${item.id}`}
                    onClick={() => {
                      void handleDismissDiscrepancy(item.id);
                    }}
                    className="rounded px-1.5 py-0.5 font-medium underline hover:opacity-80"
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : null}
        {activeHighlightError ? (
          <p role="alert" className="border-b bg-red-50 px-4 py-2 text-sm text-red-800">
            {activeHighlightError}
          </p>
        ) : null}
      </>
    ) : null;

  return (
    <div className="flex min-h-[70vh] w-full flex-1 flex-col overflow-hidden rounded-xl border bg-white">
      <div className="shrink-0 border-b px-5 py-4">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">{drawing.name}</h2>
            <p className="text-sm text-slate-500">Drawing #{drawing.id}</p>
          </div>

          <div className="text-right text-xs text-slate-500">
            <div>Source: {drawing.source || "unspecified"}</div>
            <div>
              {touchInspection
                ? `${inspectedMarks.length} inspected ${inspectedMarks.length === 1 ? "area" : "areas"}`
                : overlaysLoading
                  ? "Loading overlays…"
                  : `${regions.length} overlay region(s)`}
            </div>
          </div>
        </div>
      </div>

      <div ref={viewportRef} className="flex w-full min-h-[min(28rem,70vh)] flex-1">
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <PanZoomContainer
          fullScreen={fullScreen}
          onFullScreenChange={setFullScreen}
          toolbar={touchToolbar}
          overlay={highlightCardOverlay}
          frameActions={frameActions}
        >
          <div
            ref={layoutRef}
            className={
              fullScreen
                ? "relative inline-block max-w-none"
                : "relative flex w-full items-center justify-center"
            }
            data-testid="drawing-viewer-stage"
          >
            {!imageLoaded && !imageError && !legacyPdfEmbed ? (
              <div className="absolute inset-0 z-10 flex min-h-[240px] min-w-[320px] items-center justify-center rounded bg-card/80 text-sm text-muted-foreground">
                Loading drawing image...
              </div>
            ) : null}

            {imageError ? (
              <div className="flex min-h-[400px] min-w-[600px] items-center justify-center rounded-md border border-red-200 bg-red-50 p-6 text-sm text-red-800">
                {imageError}
              </div>
            ) : !masterSrc ? null : legacyPdfEmbed ? (
              <iframe
                title={drawing.name}
                src={masterSrc}
                className="relative z-0 block min-h-[min(75vh,36rem)] h-[min(85vh,56.25rem)] w-full max-w-[1200px] rounded-lg border border-border bg-card"
                data-testid="drawing-viewer-pdf"
              />
            ) : (
              <>
                <div className="relative inline-block" data-testid="drawing-viewer-page">
                  <img
                    ref={masterImgRef}
                    src={masterSrc}
                    alt={drawing.name}
                    style={
                      !fullScreen && fittedSize
                        ? { width: fittedSize.width, height: fittedSize.height }
                        : undefined
                    }
                    className={
                      fullScreen
                        ? "relative z-0 block h-[100dvh] w-auto max-h-none max-w-none select-none"
                        : "relative z-0 block max-h-[65vh] max-w-full object-contain select-none rounded"
                    }
                    onLoad={onMasterLoad}
                    onError={() => {
                      setImageError(messageForDrawingImageLoadFailure(drawing.fileUrl ?? ""));
                    }}
                    data-testid="drawing-viewer-image"
                    draggable={false}
                  />
                  <div
                    className="absolute inset-0 z-20"
                    onPointerDown={claimDrawPointer}
                    onPointerMove={claimDrawPointer}
                    onPointerUp={claimDrawPointer}
                  >
                    <MarkupLayer
                      markups={sheetMarkups}
                      tool={touchInspection ? "select" : tool}
                      visibleTypes={visibleTypes}
                      selectedId={selectedId}
                      onSelect={setSelectedId}
                      onCreate={(kind, points, label) => {
                        void create({
                          page,
                          kind,
                          points,
                          label,
                          inspectionType,
                          status: markupStatus,
                        }).then((made) => {
                          if (made) setSelectedId(made.id);
                        });
                      }}
                    />
                  </div>
                  {touchInspection ? (
                    <TouchHighlightLayer
                      armed={fullScreen && highlightEnabled && highlightArmed && !erasingHighlight && !savingHighlight}
                      erasing={fullScreen && highlightEnabled && erasingHighlight && !savingHighlight}
                      color={highlightColor}
                      strokeWidth={highlightThickness}
                      saved={savedHighlights}
                      drafts={draftStrokes}
                      selectedSavedId={selectedHighlightId}
                      onStroke={addHighlightStroke}
                      onEraseDraftAtPoint={eraseDraftAtPoint}
                      onEraseSavedPath={(path) => {
                        void eraseSavedAlongPath(path);
                      }}
                      onSelectSaved={setSelectedHighlightId}
                    />
                  ) : null}
                </div>

                {canRenderOverlay ? (
                  <DrawingRegionLayer
                    summary={regionSummary}
                    showInspectableAreas={showInspectableAreas}
                    onRegionHoverChange={handleRegionHoverChange}
                    onRegionClick={onRegionClick}
                  />
                ) : null}

                <RegionHoverTooltip
                  hoveredRegion={hoveredRegion}
                  anchorPosition={cursorPosition}
                />

                {canRenderOverlay && !touchInspection && visibleRegions.length > 0 ? (
                  <DrawingOverlayLayer
                    regions={visibleRegions}
                    viewerSize={{
                      width: layoutSize.width,
                      height: layoutSize.height,
                    }}
                    focusedOverlayId={focusedOverlayId}
                    showChangesOnly={overlayShowChangesOnly}
                    showInspectionStatuses={overlayShowInspectionStatuses}
                  />
                ) : null}
              </>
            )}
          </div>
        </PanZoomContainer>
        </div>
        {!legacyPdfEmbed && !touchInspection ? (
          <aside
            aria-label="Markups"
            className="flex w-[280px] shrink-0 flex-col gap-3 overflow-y-auto border-l border-slate-200 p-3"
          >
            <div role="toolbar" aria-label="Markup tools" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {MARKUP_TOOLS.map((markupTool) => (
                <button
                  key={markupTool}
                  type="button"
                  aria-pressed={tool === markupTool}
                  onClick={() => setTool(markupTool)}
                  style={{ fontWeight: tool === markupTool ? 700 : 400 }}
                >
                  {markupTool}
                </button>
              ))}
              <select aria-label="Inspection type" value={inspectionType} onChange={(event) => setInspectionType(event.target.value)}>
                {INSPECTION_TYPES.map((typeName) => <option key={typeName}>{typeName}</option>)}
              </select>
              <select aria-label="Status" value={markupStatus} onChange={(event) => setMarkupStatus(event.target.value)}>
                {INSPECTION_STATUSES.map((statusName) => <option key={statusName}>{statusName}</option>)}
              </select>
            </div>
            {markupError ? (
              <p role="alert" style={{ color: "#b00020" }}>
                {getErrorMessage(markupError, "Could not load markups.")}
              </p>
            ) : null}
            <h3 style={{ margin: 0 }}>Inspection types</h3>
            <InspectionTypeFilter summary={summary} selected={visibleTypes} onChange={setSelectedTypes} />
            {selectedMarkup ? (
              <section aria-label="Selected markup" style={{ marginTop: 8, fontSize: 13 }}>
                <strong>{selectedMarkup.kind}</strong> #{selectedMarkup.id} by {selectedMarkup.createdBy}
                <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                  <select
                    aria-label="Selected status"
                    value={selectedMarkup.status ?? ""}
                    onChange={(event) => update(selectedMarkup.id, { status: event.target.value || null })}
                  >
                    <option value="">No status</option>
                    {INSPECTION_STATUSES.map((statusName) => <option key={statusName}>{statusName}</option>)}
                  </select>
                  <button type="button" onClick={() => remove(selectedMarkup.id)}>Delete</button>
                </div>
              </section>
            ) : null}
          </aside>
        ) : null}
      </div>

      {touchInspection && !legacyPdfEmbed ? (
        <InspectionHighlightSaveModal
          open={saveModalOpen}
          strokeCount={draftStrokes.length}
          saving={savingHighlight}
          error={saveError}
          inspectionRunId={inspectionRunId}
          inspectionType={drawingInspectionType}
          inspectionLabel={inspectionLabel}
          onOpenChange={(nextOpen) => {
            setSaveModalOpen(nextOpen);
            if (!nextOpen) setSaveError(null);
          }}
          onSubmit={saveHighlights}
        />
      ) : null}
    </div>
  );
}
