import { fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { InspectionHighlightToolbar } from "@/components/drawing-workspace/inspection_highlight_toolbar";

describe("InspectionHighlightToolbar thickness", () => {
  beforeAll(() => {
    Element.prototype.scrollIntoView = vi.fn();
    Element.prototype.hasPointerCapture = vi.fn();
    Element.prototype.releasePointerCapture = vi.fn();
  });

  it("shows thickness as a dropdown and reports the chosen width", async () => {
    const onThickness = vi.fn();

    render(
      <InspectionHighlightToolbar
        armed
        color="#22C55E"
        thickness={18}
        fullScreen
        inspectionSelected
        unsavedCount={0}
        saving={false}
        onToggleArmed={vi.fn()}
        onColor={vi.fn()}
        onThickness={onThickness}
        onUndo={vi.fn()}
        onSave={vi.fn()}
      />,
    );

    const trigger = screen.getByTestId("highlight-thickness-group");
    expect(trigger).toHaveTextContent("Extra thick");
    expect(screen.queryByTestId("highlight-thickness-thin")).not.toBeInTheDocument();

    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByTestId("highlight-thickness-thin"));

    expect(onThickness).toHaveBeenCalledWith(4);
  });
});
