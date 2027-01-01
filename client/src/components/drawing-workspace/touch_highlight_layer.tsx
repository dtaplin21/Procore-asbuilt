import { useRef, useState } from "react";

import { findHitStrokeId, normalizeStroke } from "@/lib/inspection_highlight";
import { toFraction } from "@/lib/markup_geometry";
import type { Pt } from "@/types/drawing_markup";

export interface HighlightStroke {
  id: string;
  color: string;
  points: Pt[];
  strokeWidth?: number;
}

export interface TouchHighlightLayerProps {
  /** When false (and not erasing) the sheet can still be panned and saved highlights are tappable. */
  armed: boolean;
  /** When true, tapping or dragging across any highlight erases it instead of drawing. */
  erasing?: boolean;
  color: string;
  strokeWidth?: number;
  saved: HighlightStroke[];
  drafts: HighlightStroke[];
  selectedSavedId?: string | null;
  onStroke: (points: Pt[]) => void;
  onEraseDraft?: (id: string) => void;
  onEraseSaved?: (id: string) => void;
  onEraseDraftAtPoint?: (point: Pt) => void;
  onEraseSavedPath?: (points: Pt[]) => void;
  onSelectSaved?: (id: string) => void;
}

function strokePoints(points: Pt[]): string {
  return points.map((point) => point.join(",")).join(" ");
}

function HighlighterPath({
  stroke,
  defaultStrokeWidth = 18,
  testId,
  selectable = false,
  selected = false,
  onSelect,
}: {
  stroke: HighlightStroke;
  defaultStrokeWidth?: number;
  testId?: string;
  selectable?: boolean;
  selected?: boolean;
  onSelect?: () => void;
}) {
  const tapStart = useRef<{ x: number; y: number } | null>(null);
  const [keyboardFocused, setKeyboardFocused] = useState(false);
  if (stroke.points.length < 2) return null;
  const baseWidth = stroke.strokeWidth ?? defaultStrokeWidth;
  const emphasized = selected || keyboardFocused;
  return (
    <polyline
      data-testid={testId}
      data-inspection-highlight={selectable ? "true" : undefined}
      data-selected={selected ? "true" : "false"}
      data-keyboard-focused={keyboardFocused ? "true" : "false"}
      points={strokePoints(stroke.points)}
      stroke={stroke.color}
      strokeWidth={emphasized ? baseWidth + 4 : baseWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      fill="none"
      opacity={emphasized ? 0.8 : 0.55}
      vectorEffect="non-scaling-stroke"
      style={
        selectable
          ? // SVG focus outlines are measured in viewBox units. This sheet uses
            // viewBox 0 0 1 1, so Chrome's default 3px ring scales across the
            // whole drawing and paints it blue after a click.
            { pointerEvents: "stroke", cursor: "pointer", outline: "none" }
          : { pointerEvents: "none" }
      }
      role={selectable ? "button" : undefined}
      tabIndex={selectable ? 0 : undefined}
      aria-label={selectable ? `View inspection highlight ${stroke.id}` : undefined}
      onFocus={
        selectable
          ? (event) => {
              setKeyboardFocused(event.currentTarget.matches(":focus-visible"));
            }
          : undefined
      }
      onBlur={selectable ? () => setKeyboardFocused(false) : undefined}
      onPointerDown={
        selectable
          ? (event) => {
              event.stopPropagation();
              tapStart.current = { x: event.clientX, y: event.clientY };
            }
          : undefined
      }
      onPointerUp={
        selectable && onSelect
          ? (event) => {
              if (event.pointerType !== "touch" && event.pointerType !== "pen") return;
              const start = tapStart.current;
              tapStart.current = null;
              if (!start) return;
              if (Math.hypot(event.clientX - start.x, event.clientY - start.y) <= 12) {
                event.stopPropagation();
                onSelect();
              }
            }
          : undefined
      }
      onClick={
        selectable && onSelect
          ? (event) => {
              event.stopPropagation();
              onSelect();
            }
          : undefined
      }
      onKeyDown={
        selectable && onSelect
          ? (event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                event.stopPropagation();
                onSelect();
              }
            }
          : undefined
      }
    />
  );
}

/**
 * Finger (and mouse) highlighter & eraser sitting on the master sheet.
 * Coordinates are page fractions so a saved stroke lands in the same place
 * after zoom or on another iPad.
 */
export function TouchHighlightLayer({
  armed,
  erasing = false,
  color,
  strokeWidth = 18,
  saved,
  drafts,
  selectedSavedId = null,
  onStroke,
  onEraseDraft,
  onEraseSaved,
  onEraseDraftAtPoint,
  onEraseSavedPath,
  onSelectSaved,
}: TouchHighlightLayerProps) {
  const ref = useRef<HTMLDivElement>(null);
  const active = useRef(false);
  const activePointerId = useRef<number | null>(null);
  const pointsRef = useRef<Pt[]>([]);
  const eraserPathRef = useRef<Pt[]>([]);
  const erasedSavedDuringDrag = useRef<Set<string>>(new Set());
  const [live, setLive] = useState<Pt[]>([]);

  const interactive = armed || erasing;

  function pointFromEvent(event: React.PointerEvent<HTMLDivElement>): Pt {
    const box = event.currentTarget.getBoundingClientRect();
    return toFraction(box, event.clientX, event.clientY);
  }

  function tryEraseAt(point: Pt) {
    if (onEraseDraftAtPoint) {
      onEraseDraftAtPoint(point);
    } else if (onEraseDraft) {
      const draftHit = findHitStrokeId(point, drafts);
      if (draftHit) {
        onEraseDraft(draftHit);
        return;
      }
    }
    if (onEraseSavedPath) {
      eraserPathRef.current = [...eraserPathRef.current, point];
      return;
    }
    if (onEraseSaved) {
      const savedHit = findHitStrokeId(point, saved);
      if (savedHit && !erasedSavedDuringDrag.current.has(savedHit)) {
        erasedSavedDuringDrag.current.add(savedHit);
        onEraseSaved(savedHit);
      }
    }
  }

  function finish() {
    if (!active.current) return;
    active.current = false;
    activePointerId.current = null;
    erasedSavedDuringDrag.current.clear();
    if (erasing) {
      if (onEraseSavedPath && eraserPathRef.current.length > 0) {
        const path = eraserPathRef.current;
        eraserPathRef.current = [];
        onEraseSavedPath(path);
      } else {
        eraserPathRef.current = [];
      }
      return;
    }
    const stroke = normalizeStroke(pointsRef.current);
    pointsRef.current = [];
    setLive([]);
    if (stroke) onStroke(stroke);
  }

  function onPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    if (!interactive) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    if (active.current && activePointerId.current !== null && activePointerId.current !== event.pointerId) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    active.current = true;
    activePointerId.current = event.pointerId;
    const point = pointFromEvent(event);
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      /* jsdom and some embedded webviews omit pointer capture. */
    }
    if (erasing) {
      erasedSavedDuringDrag.current.clear();
      tryEraseAt(point);
      return;
    }
    pointsRef.current = [point];
    setLive([point]);
  }

  function onPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    if (!interactive || !active.current) return;
    if (activePointerId.current !== null && event.pointerId !== activePointerId.current) return;
    event.preventDefault();
    event.stopPropagation();
    const point = pointFromEvent(event);
    if (erasing) {
      tryEraseAt(point);
      return;
    }
    const last = pointsRef.current[pointsRef.current.length - 1];
    if (last && Math.hypot(point[0] - last[0], point[1] - last[1]) < 0.0015) return;
    pointsRef.current = [...pointsRef.current, point];
    setLive(pointsRef.current);
  }

  function onPointerUp(event: React.PointerEvent<HTMLDivElement>) {
    if (!interactive) return;
    if (activePointerId.current !== null && event.pointerId !== activePointerId.current) return;
    event.preventDefault();
    event.stopPropagation();
    finish();
  }

  return (
    <div
      ref={ref}
      data-testid="touch-highlight-layer"
      data-armed={armed ? "true" : "false"}
      data-erasing={erasing ? "true" : "false"}
      style={{
        position: "absolute",
        inset: 0,
        zIndex: 40,
        touchAction: "none",
        pointerEvents: interactive ? "auto" : "none",
        cursor: erasing ? "cell" : armed ? "crosshair" : "default",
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
          <HighlighterPath
            key={stroke.id}
            stroke={stroke}
            defaultStrokeWidth={strokeWidth}
            testId={`saved-highlight-${stroke.id}`}
            selectable={!interactive && Boolean(onSelectSaved)}
            selected={selectedSavedId === stroke.id}
            onSelect={onSelectSaved ? () => onSelectSaved(stroke.id) : undefined}
          />
        ))}
        {drafts.map((stroke) => (
          <HighlighterPath
            key={stroke.id}
            stroke={stroke}
            defaultStrokeWidth={strokeWidth}
            testId={`draft-highlight-${stroke.id}`}
          />
        ))}
        {!erasing && live.length >= 2 ? (
          <HighlighterPath
            stroke={{ id: "live", color, points: live, strokeWidth }}
            defaultStrokeWidth={strokeWidth}
            testId="live-highlight"
          />
        ) : null}
      </svg>
    </div>
  );
}
