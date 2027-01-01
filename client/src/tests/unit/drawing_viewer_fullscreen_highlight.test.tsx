import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import DrawingViewer from "@/components/drawings/DrawingViewer";
import { formatInspectionHighlightLabel } from "@/lib/inspection_highlight";
import type { DrawingMarkup } from "@/types/drawing_markup";
import type { DrawingWorkspaceDrawing } from "@/types/drawing_workspace";

const mockListMarkups = vi.fn();
const mockMarkupSummary = vi.fn();
const mockCreateMarkup = vi.fn();
const mockCreateMarkups = vi.fn();
const mockPatchMarkup = vi.fn();
const mockReplaceMarkupPieces = vi.fn();
const mockDeleteMarkup = vi.fn();

vi.mock("@/lib/api/markups", () => ({
  listMarkups: (...args: unknown[]) => mockListMarkups(...args),
  markupSummary: (...args: unknown[]) => mockMarkupSummary(...args),
  createMarkup: (...args: unknown[]) => mockCreateMarkup(...args),
  createMarkups: (...args: unknown[]) => mockCreateMarkups(...args),
  patchMarkup: (...args: unknown[]) => mockPatchMarkup(...args),
  replaceMarkupPieces: (...args: unknown[]) => mockReplaceMarkupPieces(...args),
  deleteMarkup: (...args: unknown[]) => mockDeleteMarkup(...args),
}));

vi.mock("@/hooks/use-inspection-runs", () => ({
  useDrawingOverlays: () => ({ data: [], isLoading: false }),
}));

const sampleDrawing: DrawingWorkspaceDrawing = {
  id: 14,
  projectId: 2,
  name: "Master.pdf",
  source: "upload",
  processingStatus: "ready",
  processingError: null,
  pageCount: 1,
  activePage: 1,
  fileUrl: "/api/projects/2/drawings/14/pages/1/image",
  sourceFileUrl: "",
  widthPx: 1200,
  heightPx: 800,
};

function renderViewer() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <DrawingViewer
        projectId={2}
        drawing={sampleDrawing}
        touchInspection
        inspectionRunId={15}
        drawingInspectionType="Civil"
        inspectionHighlightEnabled
      />
    </QueryClientProvider>,
  );
}

function drawOnLayer(layer: HTMLElement, x1: number, y1: number, x2: number, y2: number) {
  layer.getBoundingClientRect = () =>
    ({
      left: 0,
      top: 0,
      width: 200,
      height: 100,
      right: 200,
      bottom: 100,
      x: 0,
      y: 0,
      toJSON() {},
    }) as DOMRect;
  const fire = (type: string, x: number, y: number) => {
    act(() => {
      layer.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y }));
    });
  };
  fire("pointerdown", x1, y1);
  fire("pointermove", x2, y2);
  fire("pointerup", x2, y2);
}

describe("DrawingViewer full-screen inspection highlighting flow", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    if (typeof globalThis.ResizeObserver === "undefined") {
      globalThis.ResizeObserver = class {
        observe() {}
        unobserve() {}
        disconnect() {}
      } as unknown as typeof ResizeObserver;
    }
    mockListMarkups.mockResolvedValue([]);
    mockMarkupSummary.mockResolvedValue([]);
    mockCreateMarkups.mockResolvedValue([]);
  });

  it("shows colors & tools inside full screen, lets user trace, erase, and save with required modal form", async () => {
    const savedRow: DrawingMarkup = {
      id: 99,
      drawingId: 14,
      page: 1,
      kind: "polyline",
      points: [
        [0.1, 0.2],
        [0.8, 0.2],
      ],
      label: formatInspectionHighlightLabel({
        inspectionNumber: "15",
        notes: "Conduit run verified",
      }),
      inspectionType: "Civil",
      inspectionLayerId: 7,
      status: "Passed",
      color: "#F97316",
      inspectionRunId: 15,
      isInspectionHighlight: true,
      createdBy: "unknown",
      createdAt: "2026-12-10T00:00:00Z",
      updatedAt: "2026-12-10T00:00:00Z",
    };

    mockCreateMarkups.mockImplementation(async () => {
      mockListMarkups.mockResolvedValue([savedRow]);
      return [savedRow];
    });

    renderViewer();

    // Enter Full view
    fireEvent.click(screen.getByRole("button", { name: "Full view" }));
    const frame = screen.getByTestId("pan-zoom-frame");
    expect(frame).toHaveAttribute("data-fullscreen", "true");

    // Toolbar and color swatches must be rendered INSIDE the full-screen frame
    const toolbar = within(frame).getByTestId("inspection-highlight-toolbar");
    expect(within(toolbar).getByTestId("highlight-color-orange")).toBeInTheDocument();
    expect(within(toolbar).getByTestId("highlight-erase-button")).toBeInTheDocument();

    // Choose orange color (arms highlight mode)
    fireEvent.click(within(toolbar).getByTestId("highlight-color-orange"));
    const layer = within(frame).getByTestId("touch-highlight-layer");
    expect(layer).toHaveAttribute("data-armed", "true");

    // Trace first accidental stroke, then partially erase its middle -> splits into 2 pieces
    drawOnLayer(layer, 20, 80, 160, 80);
    expect(screen.getByTestId("highlight-unsaved-count")).toHaveTextContent("1 unsaved stroke");

    fireEvent.click(within(toolbar).getByTestId("highlight-erase-button"));
    expect(layer).toHaveAttribute("data-erasing", "true");
    drawOnLayer(layer, 90, 80, 92, 80);
    expect(screen.getByTestId("highlight-unsaved-count")).toHaveTextContent("2 unsaved strokes");

    // Undo the two split pieces so we start clean for the intended line
    fireEvent.click(within(toolbar).getByTestId("highlight-undo-button"));
    fireEvent.click(within(toolbar).getByTestId("highlight-undo-button"));
    expect(screen.queryByTestId("highlight-unsaved-count")).not.toBeInTheDocument();

    // Pick orange again, trace the intended line, and click Save
    fireEvent.click(within(toolbar).getByTestId("highlight-color-orange"));
    drawOnLayer(layer, 20, 20, 160, 20);
    expect(screen.getByTestId("highlight-unsaved-count")).toHaveTextContent("1 unsaved stroke");

    fireEvent.click(within(toolbar).getByTestId("highlight-save-button"));

    // Modal appears with required form
    const modal = screen.getByTestId("inspection-highlight-save-modal");
    expect(modal).toBeInTheDocument();

    // Submitting empty form is rejected
    fireEvent.click(within(modal).getByTestId("inspection-save-confirm-button"));
    expect(mockCreateMarkups).not.toHaveBeenCalled();
    expect(within(modal).getByTestId("inspection-run-identity")).toBeInTheDocument();
    expect(within(modal).getByTestId("inspection-result-error")).toBeInTheDocument();

    // Fill out required fields and save
    fireEvent.click(within(modal).getByTestId("inspection-result-pass"));
    fireEvent.change(within(modal).getByTestId("inspection-notes-input"), {
      target: { value: "Conduit run verified" },
    });
    fireEvent.click(within(modal).getByTestId("inspection-save-confirm-button"));

    await waitFor(() => {
      expect(mockCreateMarkups).toHaveBeenCalledTimes(1);
    });
    const [, drawingIdArg, payloadArg] = mockCreateMarkups.mock.calls[0];
    expect(drawingIdArg).toBe(14);
    expect(payloadArg).toHaveLength(1);
    expect(payloadArg[0]).toMatchObject({
      page: 1,
      kind: "polyline",
      color: "#F97316",
      status: "Passed",
      inspectionType: "Civil",
      inspectionRunId: 15,
      isInspectionHighlight: true,
      label: formatInspectionHighlightLabel({
        inspectionNumber: "15",
        notes: "Conduit run verified",
      }),
    });

    // Saved highlight persists on the sheet after modal closes
    await waitFor(() => {
      expect(screen.queryByTestId("inspection-highlight-save-modal")).not.toBeInTheDocument();
      expect(screen.getByTestId("saved-highlight-99")).toBeInTheDocument();
    });

    // Tapping the saved highlight opens the info banner inside full screen with its metadata
    fireEvent.click(screen.getByTestId("saved-highlight-99"));
    const banner = within(frame).getByTestId("inspection-highlight-banner");
    expect(banner).toHaveAttribute("data-variant", "card");
    expect(within(frame).getByTestId("pan-zoom-overlay")).toContainElement(banner);
    expect(within(banner).getByTestId("highlight-banner-inspection-number")).toHaveTextContent(
      "Inspection #15",
    );
    expect(within(banner).getByTestId("highlight-banner-status")).toHaveTextContent("Passed");
    expect(within(banner).getByTestId("highlight-banner-notes")).toHaveTextContent(
      "Conduit run verified",
    );

    // Dismissing the banner closes it
    fireEvent.click(within(banner).getByTestId("highlight-info-banner-close"));
    expect(screen.queryByTestId("inspection-highlight-banner")).not.toBeInTheDocument();
  });

  it("keeps highlighting locked until Full view is opened", () => {
    renderViewer();

    expect(screen.getByTestId("highlight-arm-button")).toBeDisabled();
    expect(screen.getByTestId("highlight-color-green")).toBeDisabled();
    expect(screen.getByTestId("touch-highlight-layer")).toHaveAttribute("data-armed", "false");

    fireEvent.click(screen.getByRole("button", { name: "Full view" }));
    expect(screen.getByTestId("highlight-arm-button")).not.toBeDisabled();
    fireEvent.click(screen.getByTestId("highlight-color-green"));
    expect(screen.getByTestId("touch-highlight-layer")).toHaveAttribute("data-armed", "true");
  });

  it("keeps highlight, erase, and save locked until an inspection type is selected", () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={qc}>
        <DrawingViewer projectId={2} drawing={sampleDrawing} touchInspection />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Full view" }));
    expect(screen.getByTestId("highlight-arm-button")).toBeDisabled();
    expect(screen.getByTestId("highlight-erase-button")).toBeDisabled();
    expect(screen.getByTestId("highlight-save-button")).toBeDisabled();
  });

  it("shows an error inside the modal and preserves unsaved strokes if persistence fails", async () => {
    mockCreateMarkups.mockRejectedValue(new Error("Server unreachable"));

    renderViewer();

    fireEvent.click(screen.getByRole("button", { name: "Full view" }));
    fireEvent.click(screen.getByTestId("highlight-color-green"));
    const layer = screen.getByTestId("touch-highlight-layer");
    drawOnLayer(layer, 20, 30, 160, 30);

    fireEvent.click(screen.getByTestId("highlight-save-button"));
    const modal = screen.getByTestId("inspection-highlight-save-modal");
    fireEvent.click(within(modal).getByTestId("inspection-result-fail"));
    fireEvent.change(within(modal).getByTestId("inspection-notes-input"), {
      target: { value: "Failed pressure test" },
    });
    fireEvent.click(within(modal).getByTestId("inspection-save-confirm-button"));

    await waitFor(() => {
      expect(screen.getByTestId("inspection-save-error")).toBeInTheDocument();
    });
    // Modal stays open and unsaved stroke is not lost
    expect(screen.getByTestId("inspection-highlight-save-modal")).toBeInTheDocument();
    expect(screen.getByTestId("highlight-unsaved-count")).toHaveTextContent("1 unsaved stroke");
  });

  it("handles erase failures on saved highlights gracefully with an alert", async () => {
    const savedRow: DrawingMarkup = {
      id: 77,
      drawingId: 14,
      page: 1,
      kind: "polyline",
      points: [
        [0.1, 0.5],
        [0.9, 0.5],
      ],
      label: "Inspected",
      inspectionType: "Civil",
      inspectionLayerId: 7,
      status: "Passed",
      color: "#22C55E",
      inspectionRunId: 15,
      isInspectionHighlight: true,
      createdBy: "unknown",
      createdAt: "2026-12-10T00:00:00Z",
      updatedAt: "2026-12-10T00:00:00Z",
    };
    mockListMarkups.mockResolvedValue([savedRow]);
    mockReplaceMarkupPieces.mockRejectedValue(new Error("Patch failed"));
    mockDeleteMarkup.mockRejectedValue(new Error("Delete failed"));

    renderViewer();

    await waitFor(() => {
      expect(screen.getByTestId("saved-highlight-77")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Full view" }));
    fireEvent.click(screen.getByTestId("highlight-erase-button"));
    const layer = screen.getByTestId("touch-highlight-layer");
    drawOnLayer(layer, 100, 50, 105, 50);

    await waitFor(() => {
      expect(mockReplaceMarkupPieces).toHaveBeenCalledWith(
        expect.anything(),
        77,
        expect.any(Array),
        null,
        "Civil",
      );
      expect(screen.getByRole("alert")).toHaveTextContent("Could not erase the saved highlight.");
    });
  });
});
