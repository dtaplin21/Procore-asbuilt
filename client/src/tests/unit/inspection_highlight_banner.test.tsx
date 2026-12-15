import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { InspectionHighlightBanner } from "@/components/drawing-workspace/inspection_highlight_banner";
import type { InspectionProcoreLink } from "@/lib/api/procore_inspection_links";
import type { DrawingMarkup } from "@/types/drawing_markup";

const sampleMarkup: DrawingMarkup = {
  id: 42,
  drawingId: 14,
  page: 1,
  kind: "polyline",
  points: [
    [0.1, 0.2],
    [0.8, 0.2],
  ],
  label: 'Inspected:{"inspectionNumber":"INS-1042","notes":"Verified conduit run."}',
  inspectionType: null,
  status: "Passed",
  color: "#22C55E",
  createdBy: "inspector",
  createdAt: "2026-12-10T00:00:00Z",
  updatedAt: "2026-12-10T00:00:00Z",
};

const matchedLink: InspectionProcoreLink = {
  id: 7,
  projectId: 2,
  drawingId: 14,
  markupId: 42,
  appInspectionNumber: "INS-1042",
  procoreProjectId: "555",
  procoreInspectionId: "9001",
  procoreInspectionName: "Conduit Rough-In #1042",
  procoreUrl: "https://app.procore.com/555/project/checklists/lists/9001",
  matchStatus: "matched",
  matchConfidence: 0.95,
  matchMethod: "normalized_number",
  matchReason: "Normalized number match.",
  lastSyncedAt: "2026-12-10T00:00:00Z",
};

describe("InspectionHighlightBanner with Procore view", () => {
  it("renders an enabled Procore view link pointing directly to the matched Procore inspection", () => {
    render(
      <InspectionHighlightBanner
        markup={sampleMarkup}
        procoreLink={matchedLink}
        onClose={vi.fn()}
      />,
    );

    const btn = screen.getByTestId("procore-view-button");
    expect(btn.tagName).toBe("A");
    expect(btn).toHaveAttribute(
      "href",
      "https://app.procore.com/555/project/checklists/lists/9001",
    );
    expect(btn).toHaveAttribute("target", "_blank");
    expect(screen.getByTestId("procore-match-summary")).toHaveTextContent(
      "Conduit Rough-In #1042",
    );
  });

  it("labels lexical-fallback matches distinctly from AI matches", () => {
    const { rerender } = render(
      <InspectionHighlightBanner
        markup={sampleMarkup}
        procoreLink={{ ...matchedLink, matchMethod: "rag_lexical_fallback" }}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByTestId("procore-match-summary")).toHaveTextContent(
      "lexical fallback",
    );

    rerender(
      <InspectionHighlightBanner
        markup={sampleMarkup}
        procoreLink={{ ...matchedLink, matchMethod: "ai_agent" }}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByTestId("procore-match-summary")).toHaveTextContent("AI match");
  });

  it("disables Procore view when unmatched or when URL is not http(s)", () => {
    render(
      <InspectionHighlightBanner
        markup={sampleMarkup}
        procoreLink={{
          ...matchedLink,
          procoreUrl: "javascript:alert(1)",
        }}
        onClose={vi.fn()}
      />,
    );

    const btn = screen.getByTestId("procore-view-button");
    expect(btn).toBeDisabled();
  });

  it("triggers onSyncProcore and displays sync errors cleanly", () => {
    const onSync = vi.fn();
    render(
      <InspectionHighlightBanner
        markup={sampleMarkup}
        procoreLink={null}
        procoreSyncError="No active Procore connection found."
        onSyncProcore={onSync}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByTestId("procore-sync-now-button"));
    expect(onSync).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("procore-sync-error")).toHaveTextContent(
      "No active Procore connection found.",
    );
  });

  it("displays Discrepancy Agent alerts alongside the Procore view button", () => {
    render(
      <InspectionHighlightBanner
        markup={sampleMarkup}
        procoreLink={matchedLink}
        discrepancies={[
          {
            id: 99,
            companyId: 1,
            projectId: 2,
            drawingId: 14,
            markupId: 42,
            procoreAccountInspectionId: 7,
            appInspectionNumber: "INS-1042",
            discrepancyType: "status_mismatch",
            severity: "high",
            title: "Status mismatch for Inspection #INS-1042",
            details: "Asbuilt recorded Passed, Procore shows Failed.",
            asbuiltStatus: "Passed",
            procoreStatus: "Failed",
            procoreUrl: matchedLink.procoreUrl,
            status: "open",
            detectedAt: "2026-12-10T00:00:00Z",
            updatedAt: "2026-12-10T00:00:00Z",
          },
        ]}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByTestId("highlight-discrepancy-alerts")).toBeInTheDocument();
    expect(screen.getByTestId("discrepancy-alert-status_mismatch")).toHaveTextContent(
      "Status mismatch for Inspection #INS-1042",
    );
  });
});
