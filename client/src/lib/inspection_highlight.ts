import type { Pt } from "@/types/drawing_markup";

/** Stored on the markup so saved finger marks can be drawn back as inspected areas. */
export const INSPECTED_LABEL = "Inspected";

/** Controlled vocabulary status written when a highlight is saved. */
export const INSPECTED_STATUS = "Passed";

export const HIGHLIGHT_COLORS = [
  { id: "green", name: "Green", value: "#22C55E" },
  { id: "yellow", name: "Yellow", value: "#EAB308" },
  { id: "orange", name: "Orange", value: "#F97316" },
  { id: "blue", name: "Blue", value: "#3B82F6" },
  { id: "red", name: "Red", value: "#EF4444" },
  { id: "purple", name: "Purple", value: "#A855F7" },
] as const;

export type HighlightColor = (typeof HIGHLIGHT_COLORS)[number]["value"];

const MIN_STEP = 0.002;
const MIN_SPAN = 0.004;
const MAX_POINTS = 4000;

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
