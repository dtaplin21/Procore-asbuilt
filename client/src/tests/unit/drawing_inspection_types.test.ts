import { describe, expect, it } from "vitest";

import {
  DRAWING_INSPECTION_TYPES,
  DRAWING_INSPECTION_TYPE_SLUGS,
  canonicalizeDrawingInspectionType,
  drawingInspectionTypeSlug,
} from "@shared/drawing_inspection_types";

describe("drawing inspection types", () => {
  it("keeps the photo order and hyphen aliases", () => {
    expect([...DRAWING_INSPECTION_TYPES]).toEqual([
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
    ]);
    expect(DRAWING_INSPECTION_TYPE_SLUGS).toHaveLength(12);
    expect(canonicalizeDrawingInspectionType("Mechanical-Wet")).toBe("Mechanical Wet");
    expect(canonicalizeDrawingInspectionType("Med-Gas")).toBe("Med Gas");
    expect(drawingInspectionTypeSlug("suspended ceiling")).toBe("suspended-ceiling");
    expect(canonicalizeDrawingInspectionType("Final")).toBeNull();
  });
});
