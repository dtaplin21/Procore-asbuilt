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
        inspectionRunId={15}
        inspectionType="Civil"
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.click(screen.getByTestId("inspection-save-confirm-button"));

    expect(screen.getByTestId("inspection-run-identity")).toHaveTextContent("Civil");
    expect(screen.getByTestId("inspection-result-error")).toHaveTextContent(
      "Please select Pass or Fail.",
    );
    expect(screen.getByTestId("inspection-notes-error")).toHaveTextContent("Notes are required.");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("submits the selected run identity, Pass/Fail selection, and notes and closes on success", async () => {
    const onSubmit = vi.fn().mockResolvedValue(true);
    const onOpenChange = vi.fn();

    render(
      <InspectionHighlightSaveModal
        open
        strokeCount={1}
        saving={false}
        error={null}
        inspectionRunId={900}
        inspectionType="Civil"
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.click(screen.getByTestId("inspection-result-fail"));
    fireEvent.change(screen.getByTestId("inspection-notes-input"), {
      target: { value: "  Rebar spacing off by 2 inches. " },
    });

    fireEvent.click(screen.getByTestId("inspection-save-confirm-button"));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({
        inspectionNumber: "900",
        result: "Failed",
        notes: "Rebar spacing off by 2 inches.",
      });
    });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("closes immediately after a valid save and does not wait for the server", async () => {
    let finishSave: ((ok: boolean) => void) | undefined;
    const onSubmit = vi.fn().mockImplementation(
      () =>
        new Promise<boolean>((resolve) => {
          finishSave = resolve;
        }),
    );
    const onOpenChange = vi.fn();

    render(
      <InspectionHighlightSaveModal
        open
        strokeCount={1}
        saving={false}
        error={null}
        inspectionRunId={901}
        inspectionType="Civil"
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.click(screen.getByTestId("inspection-result-pass"));
    fireEvent.change(screen.getByTestId("inspection-notes-input"), {
      target: { value: "Looks good." },
    });
    fireEvent.click(screen.getByTestId("inspection-save-confirm-button"));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1);
    });
    expect(onOpenChange).toHaveBeenCalledWith(false);

    finishSave?.(false);
  });
});
