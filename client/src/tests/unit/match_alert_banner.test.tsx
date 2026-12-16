import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { MatchAlertBanner } from "@/components/drawing-workspace/match_alert_banner";

const useInspectionMatchStatusMock = vi.fn();

vi.mock("@/hooks/use_inspection_match_status", () => ({
  useInspectionMatchStatus: (
    evidenceId: string,
    options?: { drawingId?: string; runId?: string | null },
  ) => useInspectionMatchStatusMock(evidenceId, options),
}));

describe("MatchAlertBanner", () => {
  it("renders nothing while loading", () => {
    useInspectionMatchStatusMock.mockReturnValue(null);

    const { container } = render(<MatchAlertBanner evidenceId="357" />);

    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing when match status is matched", () => {
    useInspectionMatchStatusMock.mockReturnValue({
      inspection_id: "357",
      match_status: "matched",
      bbox: { x: 0.1, y: 0.2, width: 0.3, height: 0.4 },
    });

    const { container } = render(<MatchAlertBanner evidenceId="357" />);

    expect(container).toBeEmptyDOMElement();
  });

  it("does not warn that a location is still being matched", () => {
    useInspectionMatchStatusMock.mockReturnValue({
      inspection_id: "357",
      match_status: "index_pending",
      bbox: null,
    });

    const { container } = render(
      <MatchAlertBanner evidenceId="357" drawingId="661" runId="435" />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("shows run failure message when provided", () => {
    useInspectionMatchStatusMock.mockReturnValue({
      inspection_id: "357",
      match_status: "matched",
      bbox: null,
    });

    render(
      <MatchAlertBanner
        evidenceId="357"
        runErrorMessage="[INSPECTION_NO_MASTER_SHEET_LINE] no lines"
      />,
    );

    const banner = screen.getByRole("alert");
    expect(banner).toHaveTextContent("INSPECTION_NO_MASTER_SHEET_LINE");
    expect(banner.className).toMatch(/destructive/);
  });

  it("renders nothing for legacy needs_review (placement is always automatic)", () => {
    useInspectionMatchStatusMock.mockReturnValue({
      inspection_id: "357",
      match_status: "needs_review",
      bbox: { x: 0.1, y: 0.2, width: 0.3, height: 0.4 },
    });

    const { container } = render(<MatchAlertBanner evidenceId="357" />);

    expect(container).toBeEmptyDOMElement();
  });

  it("does not warn when placement would have been insufficient or missing", () => {
    useInspectionMatchStatusMock.mockReturnValue({
      inspection_id: "357",
      match_status: "insufficient",
      bbox: null,
      reason: "Anchor box is in the legend area.",
    });

    const { container, rerender } = render(<MatchAlertBanner evidenceId="357" />);
    expect(container).toBeEmptyDOMElement();

    useInspectionMatchStatusMock.mockReturnValue({
      inspection_id: "357",
      match_status: "no_match",
      bbox: null,
    });
    rerender(<MatchAlertBanner evidenceId="357" />);
    expect(container).toBeEmptyDOMElement();
  });

});
