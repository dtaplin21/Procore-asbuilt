import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TouchHighlightLayer } from "@/components/drawing-workspace/touch_highlight_layer";
import {
  INSPECTED_LABEL,
  erasePolylineAlongPath,
  erasePolylineAtPoint,
  findHitStrokeId,
  formatInspectionHighlightLabel,
  isInspectionHighlightMarkup,
  normalizeStroke,
  parseInspectionHighlightLabel,
  pointToSegmentDistance,
  strokeHitTest,
  validateInspectionHighlightForm,
} from "@/lib/inspection_highlight";

describe("normalizeStroke", () => {
  it("turns a tap into a short stroke", () => {
    const stroke = normalizeStroke([[0.2, 0.3]]);
    expect(stroke).toHaveLength(2);
    expect(stroke?.[0]).toEqual([0.2, 0.3]);
    expect(stroke?.[1][0]).toBeCloseTo(0.212);
    expect(stroke?.[1][1]).toBe(0.3);
  });

  it("drops a stroke that cannot move off the page edge", () => {
    expect(normalizeStroke([[1, 0.3], [1, 0.3]])).toBeNull();
  });

  it("keeps a finger drag", () => {
    const stroke = normalizeStroke([
      [0.1, 0.1],
      [0.1, 0.1],
      [0.4, 0.5],
    ]);
    expect(stroke).toEqual([
      [0.1, 0.1],
      [0.4, 0.5],
    ]);
  });
});

describe("inspection highlight metadata & validation", () => {
  it("validates required inspection number, Pass/Fail result, and notes", () => {
    const empty = validateInspectionHighlightForm({
      inspectionNumber: "   ",
      result: null,
      notes: "",
    });
    expect(empty.inspectionNumber).toBeTruthy();
    expect(empty.result).toBeTruthy();
    expect(empty.notes).toBeTruthy();

    const validPass = validateInspectionHighlightForm({
      inspectionNumber: "INS-101",
      result: "Passed",
      notes: "All joints verified.",
    });
    expect(validPass).toEqual({});

    const validFail = validateInspectionHighlightForm({
      inspectionNumber: "INS-102",
      result: "Failed",
      notes: "Missing sealant on west edge.",
    });
    expect(validFail).toEqual({});
  });

  it("encodes, parses, and recognizes inspection highlight labels", () => {
    const label = formatInspectionHighlightLabel({
      inspectionNumber: "  INS-42 ",
      notes: "  Checked linework. ",
    });
    expect(parseInspectionHighlightLabel(label)).toEqual({
      inspectionNumber: "INS-42",
      notes: "Checked linework.",
    });
    expect(isInspectionHighlightMarkup({ kind: "polyline", label })).toBe(true);
    expect(isInspectionHighlightMarkup({ kind: "polyline", label: INSPECTED_LABEL })).toBe(true);
    expect(isInspectionHighlightMarkup({ kind: "rect", label })).toBe(false);
    expect(
      isInspectionHighlightMarkup({
        kind: "polyline",
        label: "plain",
        isInspectionHighlight: true,
      }),
    ).toBe(true);
    expect(parseInspectionHighlightLabel("Inspected:not-valid-json")).toBeNull();
  });
});

describe("erase hit-testing geometry", () => {
  it("computes distance from point to segment", () => {
    expect(pointToSegmentDistance([0.5, 0.5], [0, 0.5], [1, 0.5])).toBeCloseTo(0);
    expect(pointToSegmentDistance([0.5, 0.52], [0, 0.5], [1, 0.5])).toBeCloseTo(0.02);
  });

  it("hits strokes within radius and selects the topmost hit stroke", () => {
    const strokes = [
      { id: "first", points: [[0.1, 0.2], [0.9, 0.2]] as [number, number][] },
      { id: "second", points: [[0.1, 0.2], [0.9, 0.2]] as [number, number][] },
    ];
    expect(strokeHitTest([0.5, 0.21], strokes[0].points, 0.025)).toBe(true);
    expect(strokeHitTest([0.5, 0.8], strokes[0].points, 0.025)).toBe(false);
    expect(findHitStrokeId([0.5, 0.21], strokes, 0.025)).toBe("second");
    expect(findHitStrokeId([0.5, 0.8], strokes, 0.025)).toBeNull();
  });

  it("partially erases only the touched middle of a long highlight, splitting it into two pieces", () => {
    const line: [number, number][] = [
      [0.1, 0.5],
      [0.9, 0.5],
    ];
    const res = erasePolylineAtPoint(line, [0.5, 0.5], 0.05);
    expect(res.changed).toBe(true);
    expect(res.remaining).toHaveLength(2);
    // Left surviving piece ends before 0.45, right starts after 0.55
    const [left, right] = res.remaining;
    expect(left[0][0]).toBeCloseTo(0.1);
    expect(left[left.length - 1][0]).toBeLessThan(0.46);
    expect(right[0][0]).toBeGreaterThan(0.54);
    expect(right[right.length - 1][0]).toBeCloseTo(0.9);
  });

  it("trims only one end when erasing near the end, and leaves untouched lines unchanged", () => {
    const line: [number, number][] = [
      [0.1, 0.5],
      [0.9, 0.5],
    ];
    const miss = erasePolylineAtPoint(line, [0.5, 0.9], 0.02);
    expect(miss.changed).toBe(false);
    expect(miss.remaining).toEqual([line]);

    const trim = erasePolylineAlongPath(line, [[0.88, 0.5], [0.9, 0.5]], 0.05);
    expect(trim.changed).toBe(true);
    expect(trim.remaining).toHaveLength(1);
    expect(trim.remaining[0][0][0]).toBeCloseTo(0.1);
    expect(trim.remaining[0][trim.remaining[0].length - 1][0]).toBeLessThan(0.84);
  });
});

function mockRect(el: HTMLElement, width = 200, height = 100) {
  el.getBoundingClientRect = () =>
    ({
      left: 0,
      top: 0,
      width,
      height,
      right: width,
      bottom: height,
      x: 0,
      y: 0,
      toJSON() {},
    }) as DOMRect;
}

describe("TouchHighlightLayer", () => {
  it("records a finger drag only while highlighting is armed", () => {
    const onStroke = vi.fn();
    const view = render(
      <div style={{ width: 200, height: 100 }}>
        <TouchHighlightLayer
          armed
          color="#22C55E"
          saved={[]}
          drafts={[]}
          onStroke={onStroke}
        />
      </div>,
    );
    const layer = screen.getByTestId("touch-highlight-layer");
    mockRect(layer);
    const pointer = (type: string, x: number, y: number) => {
      act(() => {
        layer.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y }));
      });
    };

    pointer("pointerdown", 20, 20);
    pointer("pointermove", 160, 80);
    pointer("pointerup", 160, 80);

    expect(onStroke).toHaveBeenCalledTimes(1);
    const points = onStroke.mock.calls[0][0] as [number, number][];
    expect(points[0][0]).toBeCloseTo(0.1);
    expect(points[points.length - 1][0]).toBeCloseTo(0.8);

    onStroke.mockClear();
    view.rerender(
      <div style={{ width: 200, height: 100 }}>
        <TouchHighlightLayer
          armed={false}
          color="#22C55E"
          saved={[]}
          drafts={[]}
          onStroke={onStroke}
        />
      </div>,
    );
    pointer("pointerdown", 20, 20);
    pointer("pointerup", 160, 80);
    expect(onStroke).not.toHaveBeenCalled();
  });

  it("erases draft and saved strokes when in erase mode without creating new strokes", () => {
    const onStroke = vi.fn();
    const onEraseDraft = vi.fn();
    const onEraseSaved = vi.fn();
    render(
      <div style={{ width: 200, height: 100 }}>
        <TouchHighlightLayer
          armed={false}
          erasing
          color="#22C55E"
          saved={[{ id: "42", color: "#3B82F6", points: [[0.1, 0.8], [0.9, 0.8]] }]}
          drafts={[{ id: "draft-1", color: "#EAB308", points: [[0.1, 0.2], [0.9, 0.2]] }]}
          onStroke={onStroke}
          onEraseDraft={onEraseDraft}
          onEraseSaved={onEraseSaved}
        />
      </div>,
    );
    const layer = screen.getByTestId("touch-highlight-layer");
    mockRect(layer);
    const pointer = (type: string, x: number, y: number) => {
      act(() => {
        layer.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y }));
      });
    };

    // Tap on draft stroke at y=20 (0.2)
    pointer("pointerdown", 100, 20);
    pointer("pointerup", 100, 20);
    expect(onEraseDraft).toHaveBeenCalledWith("draft-1");
    expect(onStroke).not.toHaveBeenCalled();

    // Drag across saved stroke at y=80 (0.8) — should deduplicate to one delete call
    pointer("pointerdown", 60, 80);
    pointer("pointermove", 120, 80);
    pointer("pointerup", 140, 80);
    expect(onEraseSaved).toHaveBeenCalledTimes(1);
    expect(onEraseSaved).toHaveBeenCalledWith("42");
    expect(onStroke).not.toHaveBeenCalled();
  });

  it("invokes onSelectSaved when a saved highlight is tapped while idle, but not while armed", () => {
    const onSelectSaved = vi.fn();
    const view = render(
      <div style={{ width: 200, height: 100 }}>
        <TouchHighlightLayer
          armed={false}
          erasing={false}
          color="#22C55E"
          saved={[{ id: "42", color: "#3B82F6", points: [[0.1, 0.5], [0.9, 0.5]] }]}
          drafts={[]}
          onStroke={vi.fn()}
          onSelectSaved={onSelectSaved}
        />
      </div>,
    );

    const savedPath = screen.getByTestId("saved-highlight-42");
    act(() => {
      savedPath.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(onSelectSaved).toHaveBeenCalledWith("42");
    expect(savedPath).toHaveAttribute("data-inspection-highlight", "true");
    expect(savedPath).toHaveStyle({ outline: "none" });

    onSelectSaved.mockClear();
    view.rerender(
      <div style={{ width: 200, height: 100 }}>
        <TouchHighlightLayer
          armed
          erasing={false}
          color="#22C55E"
          saved={[{ id: "42", color: "#3B82F6", points: [[0.1, 0.5], [0.9, 0.5]] }]}
          drafts={[]}
          onStroke={vi.fn()}
          onSelectSaved={onSelectSaved}
        />
      </div>,
    );
    act(() => {
      screen.getByTestId("saved-highlight-42").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(onSelectSaved).not.toHaveBeenCalled();
  });
});
