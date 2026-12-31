import type { Pt } from "@/types/drawing_markup";

/** Stored on legacy markups so saved finger marks can be drawn back as inspected areas. */
export const INSPECTED_LABEL = "Inspected";

/** Prefix for structured inspection highlight labels storing inspection number and notes. */
export const INSPECTION_HIGHLIGHT_PREFIX = "Inspected:";

/** Default controlled vocabulary status written when a highlight is saved. */
export const INSPECTED_STATUS = "Passed";

export type InspectionHighlightResult = "Passed" | "Failed";

export interface InspectionHighlightFormValues {
  inspectionNumber?: string;
  result: InspectionHighlightResult | null;
  notes: string;
}

export interface InspectionHighlightMetadata {
  inspectionNumber: string;
  result: InspectionHighlightResult;
  notes: string;
}

export interface InspectionHighlightFormErrors {
  inspectionNumber?: string;
  result?: string;
  notes?: string;
}

export const HIGHLIGHT_COLORS = [
  { id: "green", name: "Green", value: "#22C55E" },
  { id: "yellow", name: "Yellow", value: "#EAB308" },
  { id: "orange", name: "Orange", value: "#F97316" },
  { id: "blue", name: "Blue", value: "#3B82F6" },
  { id: "red", name: "Red", value: "#EF4444" },
  { id: "purple", name: "Purple", value: "#A855F7" },
] as const;

export type HighlightColor = (typeof HIGHLIGHT_COLORS)[number]["value"];

/** Four highlight stroke thickness options (current 18px is the thickest). */
export const HIGHLIGHT_THICKNESSES = [
  { id: "thin", label: "Thin", width: 4 },
  { id: "medium", label: "Medium", width: 8 },
  { id: "thick", label: "Thick", width: 13 },
  { id: "extra-thick", label: "Extra thick", width: 18 },
] as const;

export type HighlightThickness = (typeof HIGHLIGHT_THICKNESSES)[number]["width"];

export const DEFAULT_HIGHLIGHT_THICKNESS: HighlightThickness = 18;

const MIN_STEP = 0.002;
const MIN_SPAN = 0.004;
const MAX_POINTS = 4000;

/** Default hit-test radius in normalized [0, 1] page coordinates for finger erasing. */
export const DEFAULT_ERASE_RADIUS = 0.018;

/**
 * Drop points that sit on top of each other and turn a finger tap into a
 * short stroke so a single touch still marks a spot.
 */
export function normalizeStroke(points: Pt[]): Pt[] | null {
  if (points.length === 0) return null;
  const deduped: Pt[] = [];
  for (const point of points) {
    const last = deduped[deduped.length - 1];
    if (!last || Math.hypot(point[0] - last[0], point[1] - last[1]) >= MIN_STEP) {
      deduped.push(point);
    }
    if (deduped.length >= MAX_POINTS) break;
  }
  if (deduped.length === 1) {
    const [x, y] = deduped[0];
    deduped.push([Math.min(1, x + 0.012), y]);
  }
  const [x0, y0] = deduped[0];
  const moved = deduped.some((point) => Math.hypot(point[0] - x0, point[1] - y0) >= MIN_SPAN);
  if (!moved) return null;
  return deduped;
}

/** Validate the required inspection highlight save modal fields. */
export function validateInspectionHighlightForm(
  values: InspectionHighlightFormValues,
): InspectionHighlightFormErrors {
  const errors: InspectionHighlightFormErrors = {};
  if (values.inspectionNumber !== undefined && !values.inspectionNumber.trim()) {
    errors.inspectionNumber = "Inspection number is required.";
  }
  if (values.result !== "Passed" && values.result !== "Failed") {
    errors.result = "Please select Pass or Fail.";
  }
  if (!values.notes.trim()) {
    errors.notes = "Notes are required.";
  }
  return errors;
}

/** Encode inspection number and notes into a DrawingMarkup label without needing a schema change. */
export function formatInspectionHighlightLabel(meta: {
  inspectionNumber: string;
  notes: string;
}): string {
  return `${INSPECTION_HIGHLIGHT_PREFIX}${JSON.stringify({
    inspectionNumber: meta.inspectionNumber.trim(),
    notes: meta.notes.trim(),
  })}`;
}

/** Decode structured inspection highlight metadata from a DrawingMarkup label. */
export function parseInspectionHighlightLabel(
  label: string | null | undefined,
): { inspectionNumber: string; notes: string } | null {
  if (!label || !label.startsWith(INSPECTION_HIGHLIGHT_PREFIX)) return null;
  try {
    const parsed = JSON.parse(label.slice(INSPECTION_HIGHLIGHT_PREFIX.length)) as unknown;
    if (!parsed || typeof parsed !== "object") return null;
    const record = parsed as Record<string, unknown>;
    const inspectionNumber =
      typeof record.inspectionNumber === "string" ? record.inspectionNumber : "";
    const notes = typeof record.notes === "string" ? record.notes : "";
    return { inspectionNumber, notes };
  } catch {
    return null;
  }
}

/** True if a DrawingMarkup row represents a saved finger inspection highlight. */
export function isInspectionHighlightMarkup(markup: {
  kind: string;
  label?: string | null;
  isInspectionHighlight?: boolean | null;
  is_inspection_highlight?: boolean | null;
}): boolean {
  if (markup.isInspectionHighlight === true || markup.is_inspection_highlight === true) {
    return true;
  }
  if (markup.isInspectionHighlight === false || markup.is_inspection_highlight === false) {
    return false;
  }
  if (markup.kind !== "polyline") return false;
  if (markup.label === INSPECTED_LABEL) return true;
  return Boolean(markup.label && markup.label.startsWith(INSPECTION_HIGHLIGHT_PREFIX));
}

/** Shortest Euclidean distance from a point to a line segment in normalized coordinates. */
export function pointToSegmentDistance(point: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) return Math.hypot(point[0] - a[0], point[1] - a[1]);
  const t = Math.max(0, Math.min(1, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / lenSq));
  const projX = a[0] + t * dx;
  const projY = a[1] + t * dy;
  return Math.hypot(point[0] - projX, point[1] - projY);
}

/** True if a pointer position touches any segment of a polyline stroke within radius. */
export function strokeHitTest(
  point: Pt,
  points: Pt[],
  radius: number = DEFAULT_ERASE_RADIUS,
): boolean {
  if (points.length === 0) return false;
  if (points.length === 1) {
    return Math.hypot(point[0] - points[0][0], point[1] - points[0][1]) <= radius;
  }
  for (let i = 0; i < points.length - 1; i += 1) {
    if (pointToSegmentDistance(point, points[i], points[i + 1]) <= radius) {
      return true;
    }
  }
  return false;
}

/** Return the topmost (most recent) stroke id hit by `point`, or null if none. */
export function findHitStrokeId<T extends { id: string; points: Pt[] }>(
  point: Pt,
  strokes: readonly T[],
  radius: number = DEFAULT_ERASE_RADIUS,
): string | null {
  for (let i = strokes.length - 1; i >= 0; i -= 1) {
    if (strokeHitTest(point, strokes[i].points, radius)) {
      return strokes[i].id;
    }
  }
  return null;
}

/** Subdivide long polyline segments so partial erasing works cleanly even on sparse 2-point lines. */
export function subdividePolyline(points: Pt[], maxStep: number): Pt[] {
  if (points.length < 2 || maxStep <= 0) return points;
  const out: Pt[] = [points[0]];
  for (let i = 0; i < points.length - 1; i += 1) {
    const a = points[i];
    const b = points[i + 1];
    const dist = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const steps = Math.max(1, Math.ceil(dist / maxStep));
    for (let s = 1; s <= steps; s += 1) {
      const t = s / steps;
      out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
    }
  }
  return out;
}

/**
 * Erase only the portion of a polyline touched by `eraserPoint` within `radius`.
 * Returns `{ changed, remaining }` where `remaining` has 0, 1, or 2+ surviving sub-strokes.
 */
export function erasePolylineAtPoint(
  points: Pt[],
  eraserPoint: Pt,
  radius: number = DEFAULT_ERASE_RADIUS,
): { changed: boolean; remaining: Pt[][] } {
  if (!strokeHitTest(points.length > 0 ? eraserPoint : [0, 0], points, radius)) {
    return { changed: false, remaining: [points] };
  }
  const dense = subdividePolyline(points, Math.max(0.004, radius * 0.45));
  const remaining: Pt[][] = [];
  let current: Pt[] = [];

  for (const pt of dense) {
    const inside = Math.hypot(pt[0] - eraserPoint[0], pt[1] - eraserPoint[1]) <= radius;
    if (inside) {
      if (current.length >= 2) {
        const cleaned = normalizeStroke(current);
        if (cleaned) remaining.push(cleaned);
      }
      current = [];
    } else {
      current.push(pt);
    }
  }
  if (current.length >= 2) {
    const cleaned = normalizeStroke(current);
    if (cleaned) remaining.push(cleaned);
  }

  return { changed: true, remaining };
}

/**
 * Apply a sequence of eraser points (from a finger swipe) to a polyline,
 * erasing only the segments touched along the swipe path.
 */
export function erasePolylineAlongPath(
  points: Pt[],
  eraserPath: readonly Pt[],
  radius: number = DEFAULT_ERASE_RADIUS,
): { changed: boolean; remaining: Pt[][] } {
  if (eraserPath.length === 0) return { changed: false, remaining: [points] };
  let pieces: Pt[][] = [points];
  let anyChanged = false;

  for (const eraserPt of eraserPath) {
    const nextPieces: Pt[][] = [];
    for (const piece of pieces) {
      const res = erasePolylineAtPoint(piece, eraserPt, radius);
      if (res.changed) anyChanged = true;
      nextPieces.push(...res.remaining);
    }
    pieces = nextPieces;
    if (pieces.length === 0) break;
  }

  return { changed: anyChanged, remaining: pieces };
}
