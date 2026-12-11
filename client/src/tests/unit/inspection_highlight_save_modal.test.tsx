import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { InspectionHighlightSaveModal } from "@/components/drawing-workspace/inspection_highlight_save_modal";

describe("InspectionHighlightSaveModal", () => {
  it("blocks submit and shows validation errors when required fields are missing", async () => {
    const onSubmit = vi.fn().mockResolvedValue(true);
    const onOpenChange = vi.fn();

    render(
      <InspectionHighlightSaveModal
        open
        strokeCount={2}
        saving={false}
        error={null}
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.click(screen.getByTestId("inspection-save-confirm-button"));

    expect(screen.getByTestId("inspection-number-error")).toHaveTextContent(
      "Inspection number is required.",
    );
    expect(screen.getByTestId("inspection-result-error")).toHaveTextContent(
      "Please select Pass or Fail.",
    );
    expect(screen.getByTestId("inspection-notes-error")).toHaveTextContent("Notes are required.");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("submits trimmed inspection number, Pass/Fail selection, and notes and closes on success", async () => {
    const onSubmit = vi.fn().mockResolvedValue(true);
    const onOpenChange = vi.fn();

    render(
      <InspectionHighlightSaveModal
        open
        strokeCount={1}
        saving={false}
        error={null}
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.change(screen.getByTestId("inspection-number-input"), {
      target: { value: "  INS-900 " },
    });
    fireEvent.click(screen.getByTestId("inspection-result-fail"));
    fireEvent.change(screen.getByTestId("inspection-notes-input"), {
      target: { value: "  Rebar spacing off by 2 inches. " },
    });

    fireEvent.click(screen.getByTestId("inspection-save-confirm-button"));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({
        inspectionNumber: "INS-900",
        result: "Failed",
        notes: "Rebar spacing off by 2 inches.",
      });
    });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("displays server error and keeps modal open when save fails", async () => {
    const onSubmit = vi.fn().mockResolvedValue(false);
    const onOpenChange = vi.fn();

    render(
      <InspectionHighlightSaveModal
        open
        strokeCount={1}
        saving={false}
        error="Network error while saving highlight."
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getByTestId("inspection-save-error")).toHaveTextContent(
      "Network error while saving highlight.",
    );

    fireEvent.change(screen.getByTestId("inspection-number-input"), {
      target: { value: "INS-901" },
    });
    fireEvent.click(screen.getByTestId("inspection-result-pass"));
    fireEvent.change(screen.getByTestId("inspection-notes-input"), {
      target: { value: "Looks good." },
    });
    fireEvent.click(screen.getByTestId("inspection-save-confirm-button"));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1);
    });
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });
});
