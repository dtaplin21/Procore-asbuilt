/**
 * Drawing-page inspection type catalog.
 *
 * Independent of VocabCategory.InspectionType. Keep canonical names and
 * slug order aligned with backend/services/drawing_inspection_types.py.
 */

export const DRAWING_INSPECTION_TYPES = [
  "Civil",
  "Structural",
  "Architectural",
  "Fire Protection",
  "Mechanical Dry",
  "Electrical",
  "Mechanical Wet",
  "Plumbing",
  "Med Gas",
  "Drywall",
  "Suspended Ceiling",
  "Firestopping",
] as const;

export type DrawingInspectionType = (typeof DRAWING_INSPECTION_TYPES)[number];

export const DRAWING_INSPECTION_TYPE_SLUGS = [
  "civil",
  "structural",
  "architectural",
  "fire-protection",
  "mechanical-dry",
  "electrical",
  "mechanical-wet",
  "plumbing",
  "med-gas",
  "drywall",
  "suspended-ceiling",
  "firestopping",
] as const;

export type DrawingInspectionTypeSlug = (typeof DRAWING_INSPECTION_TYPE_SLUGS)[number];

const EXTRA_ALIASES: Record<string, DrawingInspectionType> = {
  fp: "Fire Protection",
  "medical gas": "Med Gas",
  "fire stopping": "Firestopping",
};

function normalizeSurface(value: string): string {
  return value.trim().toLowerCase().replace(/-/g, " ").replace(/\s+/g, " ");
}

const LOOKUP: Record<string, DrawingInspectionType> = (() => {
  const lookup: Record<string, DrawingInspectionType> = {};
  DRAWING_INSPECTION_TYPES.forEach((canonical, index) => {
    lookup[normalizeSurface(canonical)] = canonical;
    lookup[normalizeSurface(DRAWING_INSPECTION_TYPE_SLUGS[index])] = canonical;
  });
  for (const [alias, canonical] of Object.entries(EXTRA_ALIASES)) {
    lookup[normalizeSurface(alias)] = canonical;
  }
  return lookup;
})();

const SLUG_BY_CANONICAL: Record<DrawingInspectionType, DrawingInspectionTypeSlug> =
  Object.fromEntries(
    DRAWING_INSPECTION_TYPES.map((canonical, index) => [
      canonical,
      DRAWING_INSPECTION_TYPE_SLUGS[index],
    ]),
  ) as Record<DrawingInspectionType, DrawingInspectionTypeSlug>;

/** Map trim/case/hyphen/slug variants to a canonical catalog name. */
export function canonicalizeDrawingInspectionType(
  value: string | null | undefined,
): DrawingInspectionType | null {
  if (value == null) return null;
  const needle = normalizeSurface(String(value));
  if (!needle) return null;
  return LOOKUP[needle] ?? null;
}

export function drawingInspectionTypeSlug(
  value: string | null | undefined,
): DrawingInspectionTypeSlug | null {
  const canonical = canonicalizeDrawingInspectionType(value);
  if (canonical == null) return null;
  return SLUG_BY_CANONICAL[canonical];
}

export function isDrawingInspectionType(
  value: string | null | undefined,
): value is DrawingInspectionType {
  return canonicalizeDrawingInspectionType(value) != null;
}
