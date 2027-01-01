import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useDrawingMarkups } from "@/hooks/useDrawingMarkups";
import type { DrawingMarkup } from "@/types/drawing_markup";

const mockListMarkups = vi.fn();
const mockMarkupSummary = vi.fn();
const mockCreateMarkups = vi.fn();
const mockReplaceMarkupPieces = vi.fn();

vi.mock("@/lib/api/markups", () => ({
  listMarkups: (...args: unknown[]) => mockListMarkups(...args),
  markupSummary: (...args: unknown[]) => mockMarkupSummary(...args),
  createMarkup: vi.fn(),
  createMarkups: (...args: unknown[]) => mockCreateMarkups(...args),
  patchMarkup: vi.fn(),
  replaceMarkupPieces: (...args: unknown[]) => mockReplaceMarkupPieces(...args),
  deleteMarkup: vi.fn(),
}));

vi.mock("@/hooks/use-toast", () => ({
  toast: vi.fn(),
}));

function highlight(id: number, inspectionType: string): DrawingMarkup {
  return {
    id,
    drawingId: 14,
    page: 1,
    kind: "polyline",
    points: [
      [0.1, 0.1],
      [0.2, 0.2],
    ],
    label: "Inspected",
    inspectionType,
    status: "Passed",
    color: "#22C55E",
    createdBy: "tester",
    createdAt: "2026-12-31T00:00:00Z",
    updatedAt: "2026-12-31T00:00:00Z",
    inspectionLayerId: id,
    isInspectionHighlight: true,
  };
}

describe("useDrawingMarkups", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockMarkupSummary.mockResolvedValue([]);
  });

  it("ignores a stale Civil response after switching to Electrical", async () => {
    let resolveCivil: ((rows: DrawingMarkup[]) => void) | undefined;
    mockListMarkups.mockImplementation(
      (
        _opts: unknown,
        _drawingId: unknown,
        _page: unknown,
        _runId: unknown,
        inspectionType: string | null,
      ) => {
        if (inspectionType === "Civil") {
          return new Promise<DrawingMarkup[]>((resolve) => {
            resolveCivil = resolve;
          });
        }
        return Promise.resolve([highlight(2, "Electrical")]);
      },
    );

    const { result, rerender } = renderHook(
      ({ inspectionType }) =>
        useDrawingMarkups(14, 1, { inspectionType }),
      { initialProps: { inspectionType: "Civil" } },
    );

    await waitFor(() => {
      expect(mockListMarkups).toHaveBeenCalled();
    });
    expect(result.current.markups).toEqual([]);

    rerender({ inspectionType: "Electrical" });
    expect(result.current.markups).toEqual([]);

    await waitFor(() => {
      expect(result.current.markups.map((row) => row.inspectionType)).toEqual([
        "Electrical",
      ]);
    });

    await act(async () => {
      resolveCivil?.([highlight(1, "Civil")]);
    });

    expect(result.current.markups.map((row) => row.inspectionType)).toEqual([
      "Electrical",
    ]);
  });

  it("keeps Electrical highlights after a Civil save finishes following a type switch", async () => {
    let resolveSave: ((rows: DrawingMarkup[]) => void) | undefined;
    mockListMarkups.mockImplementation(
      (
        _opts: unknown,
        _drawingId: unknown,
        _page: unknown,
        _runId: unknown,
        inspectionType: string | null,
      ) => {
        if (inspectionType === "Electrical") {
          return Promise.resolve([highlight(2, "Electrical")]);
        }
        return Promise.resolve([highlight(1, "Civil")]);
      },
    );
    mockCreateMarkups.mockImplementation(
      () =>
        new Promise<DrawingMarkup[]>((resolve) => {
          resolveSave = resolve;
        }),
    );

    const { result, rerender } = renderHook(
      ({ inspectionType }) =>
        useDrawingMarkups(14, 1, { inspectionType }),
      { initialProps: { inspectionType: "Civil" } },
    );

    await waitFor(() => {
      expect(result.current.markups.map((row) => row.inspectionType)).toEqual([
        "Civil",
      ]);
    });

    let savePromise: Promise<DrawingMarkup[] | null> | undefined;
    act(() => {
      savePromise = result.current.createMany([
        {
          page: 1,
          kind: "polyline",
          points: [
            [0.1, 0.1],
            [0.2, 0.2],
          ],
          inspectionType: "Civil",
          isInspectionHighlight: true,
        },
      ]);
    });

    rerender({ inspectionType: "Electrical" });
    expect(result.current.markups).toEqual([]);

    await waitFor(() => {
      expect(result.current.markups.map((row) => row.inspectionType)).toEqual([
        "Electrical",
      ]);
    });

    await act(async () => {
      resolveSave?.([highlight(1, "Civil")]);
      await savePromise;
    });

    expect(result.current.markups.map((row) => row.inspectionType)).toEqual([
      "Electrical",
    ]);
    expect(
      result.current.markups.some((row) => row.inspectionType === "Civil"),
    ).toBe(false);
  });
});
