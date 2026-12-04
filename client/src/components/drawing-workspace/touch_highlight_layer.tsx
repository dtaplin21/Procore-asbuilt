import { useRef, useState } from "react";

import { normalizeStroke } from "@/lib/inspection_highlight";
import { toFraction } from "@/lib/markup_geometry";
import type { Pt } from "@/types/drawing_markup";

export interface HighlightStroke {
  id: string;
  color: string;
  points: Pt[];
}

export interface TouchHighlightLayerProps {
  /** When false the sheet can still be panned and regions stay tappable. */
  armed: boolean;
  color: string;
  saved: HighlightStroke[];
  drafts: HighlightStroke[];
  onStroke: (points: Pt[]) => void;
}

function strokePoints(points: Pt[]): string {
  return points.map((point) => point.join(",")).join(" ");
}

function HighlighterPath({
  stroke,
  testId,
}: {
  stroke: HighlightStroke;
  testId?: string;
}) {
  if (stroke.points.length < 2) return null;
  return (
    <polyline
      data-testid={testId}
      points={strokePoints(stroke.points)}
      stroke={stroke.color}
      strokeWidth={36}
      strokeLinecap="round"
      strokeLinejoin="round"
      fill="none"
      opacity={0.55}
      vectorEffect="non-scaling-stroke"
    />
  );
}

/**
 * Finger (and mouse) highlighter sitting on the master sheet.
 * Coordinates are page fractions so a saved stroke lands in the same place
 * after zoom or on another iPad.
 */
export function TouchHighlightLayer({
  armed,
  color,
  saved,
  drafts,
  onStroke,
}: TouchHighlightLayerProps) {
  const ref = useRef<HTMLDivElement>(null);
  const active = useRef(false);
  const pointsRef = useRef<Pt[]>([]);
  const [live, setLive] = useState<Pt[]>([]);

  function pointFromEvent(event: React.PointerEvent<HTMLDivElement>): Pt {
    const box = event.currentTarget.getBoundingClientRect();
    return toFraction(box, event.clientX, event.clientY);
  }

  function finish() {
    if (!active.current) return;
    active.current = false;
    const stroke = normalizeStroke(pointsRef.current);
    pointsRef.current = [];
    setLive([]);
    if (stroke) onStroke(stroke);
  }

  function onPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    if (!armed) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    active.current = true;
    const point = pointFromEvent(event);
    pointsRef.current = [point];
    setLive([point]);
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      /* jsdom and some embedded webviews omit pointer capture. */
    }
  }

  function onPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    if (!armed || !active.current) return;
    event.preventDefault();
    event.stopPropagation();
    const point = pointFromEvent(event);
    const last = pointsRef.current[pointsRef.current.length - 1];
    if (last && Math.hypot(point[0] - last[0], point[1] - last[1]) < 0.0015) return;
    pointsRef.current = [...pointsRef.current, point];
    setLive(pointsRef.current);
  }

  function onPointerUp(event: React.PointerEvent<HTMLDivElement>) {
    if (!armed) return;
    event.preventDefault();
    event.stopPropagation();
    finish();
  }

  return (
    <div
      ref={ref}
      data-testid="touch-highlight-layer"
      data-armed={armed ? "true" : "false"}
      style={{
        position: "absolute",
        inset: 0,
        zIndex: 40,
        touchAction: "none",
        pointerEvents: armed ? "auto" : "none",
        cursor: armed ? "crosshair" : "default",
      }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    >
      <svg
        viewBox="0 0 1 1"
        preserveAspectRatio="none"
        width="100%"
        height="100%"
        style={{ position: "absolute", inset: 0, overflow: "visible" }}
      >
        {saved.map((stroke) => (
          <HighlighterPath key={stroke.id} stroke={stroke} testId={`saved-highlight-${stroke.id}`} />
        ))}
        {drafts.map((stroke) => (
          <HighlighterPath key={stroke.id} stroke={stroke} testId={`draft-highlight-${stroke.id}`} />
        ))}
        {live.length >= 2 ? (
          <HighlighterPath
            stroke={{ id: "live", color, points: live }}
            testId="live-highlight"
          />
        ) : null}
      </svg>
    </div>
  );
}
