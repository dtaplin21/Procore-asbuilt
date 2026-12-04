import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TouchHighlightLayer } from "@/components/drawing-workspace/touch_highlight_layer";
import { normalizeStroke } from "@/lib/inspection_highlight";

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
});
