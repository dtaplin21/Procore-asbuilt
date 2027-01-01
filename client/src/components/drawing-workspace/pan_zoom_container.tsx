import { ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

type Point = {
  x: number;
  y: number;
};

type TransformState = {
  scale: number;
  x: number;
  y: number;
};

type PointerMap = Map<number, Point>;

type DragState = {
  pointerId: number;
  startPointer: Point;
  startTransform: TransformState;
};

type PinchState = {
  startDistance: number;
  startMidpoint: Point;
  startTransform: TransformState;
};

type Props = {
  children: ReactNode;
  minScale?: number;
  maxScale?: number;
  initialScale?: number;
  /** Increment to open the sheet across the screen from a parent control. */
  fitToken?: number;
  /** When set, the parent owns fullscreen. The sheet then fills the screen. */
  fullScreen?: boolean;
  onFullScreenChange?: (fullScreen: boolean) => void;
  /** Size the sheet to the viewer instead of the artwork's pixel size. */
  fillViewport?: boolean;
  /** Optional toolbar rendered inside the frame so it stays visible in full screen mode. */
  toolbar?: ReactNode;
  /** Extra controls in the frame header, next to Full view and Reset view. */
  frameActions?: ReactNode;
  /** Floats above the sheet; it does not pan or zoom with the drawing. */
  overlay?: ReactNode;
};

const stopPanZoom = (event: { stopPropagation: () => void }) => event.stopPropagation();

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}

function distanceBetween(a: Point, b: Point) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  return Math.sqrt(dx * dx + dy * dy);
}

function midpointBetween(a: Point, b: Point): Point {
  return {
    x: (a.x + b.x) / 2,
    y: (a.y + b.y) / 2,
  };
}

export default function PanZoomContainer({
  children,
  minScale = 0.1,
  maxScale = 5,
  initialScale = 1,
  fitToken = 0,
  fullScreen: fullScreenProp,
  onFullScreenChange,
  fillViewport = false,
  toolbar,
  frameActions,
  overlay,
}: Props) {
  const [uncontrolledFullScreen, setUncontrolledFullScreen] = useState(false);
  const fullScreen = fullScreenProp ?? uncontrolledFullScreen;
  const setFullScreen = useCallback(
    (next: boolean) => {
      if (onFullScreenChange) onFullScreenChange(next);
      else setUncontrolledFullScreen(next);
    },
    [onFullScreenChange],
  );
  const containerRef = useRef<HTMLDivElement | null>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);

  const [transform, setTransform] = useState<TransformState>({
    scale: initialScale,
    x: 0,
    y: 0,
  });

  const [isDragging, setIsDragging] = useState(false);
  const [isPinching, setIsPinching] = useState(false);

  const activePointersRef = useRef<PointerMap>(new Map());
  const dragRef = useRef<DragState | null>(null);
  const pinchRef = useRef<PinchState | null>(null);

  const beginPinchIfPossible = useCallback(() => {
    const pointers = Array.from(activePointersRef.current.values());
    if (pointers.length !== 2) return;

    const [p1, p2] = pointers;
    const startDistance = distanceBetween(p1, p2);
    const startMidpoint = midpointBetween(p1, p2);

    pinchRef.current = {
      startDistance,
      startMidpoint,
      startTransform: transform,
    };

    dragRef.current = null;
    setIsDragging(false);
    setIsPinching(true);
  }, [transform]);

  const endPinch = useCallback(() => {
    pinchRef.current = null;
    setIsPinching(false);
  }, []);

  const handleWheel = useCallback(
    (event: WheelEvent) => {
      event.preventDefault();

      const container = containerRef.current;
      if (!container) return;

      const rect = container.getBoundingClientRect();
      const pointerX = event.clientX - rect.left;
      const pointerY = event.clientY - rect.top;

      const zoomIntensity = 0.0015;
      const scaleDelta = Math.exp(-event.deltaY * zoomIntensity);

      setTransform((current) => {
        const nextScale = clamp(current.scale * scaleDelta, minScale, maxScale);

        const worldX = (pointerX - current.x) / current.scale;
        const worldY = (pointerY - current.y) / current.scale;

        const nextX = pointerX - worldX * nextScale;
        const nextY = pointerY - worldY * nextScale;

        return {
          scale: nextScale,
          x: nextX,
          y: nextY,
        };
      });
    },
    [minScale, maxScale]
  );

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    container.addEventListener("wheel", handleWheel, { passive: false });
    return () => container.removeEventListener("wheel", handleWheel);
  }, [handleWheel]);

  const handlePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const container = event.currentTarget;
      if (typeof container.setPointerCapture === "function") {
        try {
          container.setPointerCapture(event.pointerId);
        } catch {
          /* Pointer is already released, or this event was not a live capture. */
        }
      }

      const rect = container.getBoundingClientRect();
      const point = {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      };

      activePointersRef.current.set(event.pointerId, point);

      const pointerCount = activePointersRef.current.size;

      if (pointerCount === 1) {
        dragRef.current = {
          pointerId: event.pointerId,
          startPointer: point,
          startTransform: transform,
        };
        setIsDragging(true);
        setIsPinching(false);
      } else if (pointerCount === 2) {
        beginPinchIfPossible();
      }
    },
    [transform, beginPinchIfPossible]
  );

  const handlePointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const container = event.currentTarget;
      const rect = container.getBoundingClientRect();

      const point = {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      };

      if (!activePointersRef.current.has(event.pointerId)) {
        return;
      }

      activePointersRef.current.set(event.pointerId, point);

      const pointers = Array.from(activePointersRef.current.values());

      if (pointers.length === 2 && pinchRef.current) {
        const [p1, p2] = pointers;
        const currentDistance = distanceBetween(p1, p2);
        const currentMidpoint = midpointBetween(p1, p2);

        const pinchState = pinchRef.current;

        const rawScale =
          pinchState.startTransform.scale *
          (currentDistance / pinchState.startDistance);

        const nextScale = clamp(rawScale, minScale, maxScale);

        const startWorldX =
          (pinchState.startMidpoint.x - pinchState.startTransform.x) /
          pinchState.startTransform.scale;
        const startWorldY =
          (pinchState.startMidpoint.y - pinchState.startTransform.y) /
          pinchState.startTransform.scale;

        const nextX = currentMidpoint.x - startWorldX * nextScale;
        const nextY = currentMidpoint.y - startWorldY * nextScale;

        setTransform({
          scale: nextScale,
          x: nextX,
          y: nextY,
        });

        return;
      }

      if (pointers.length === 1 && dragRef.current) {
        const dragState = dragRef.current;

        if (dragState.pointerId !== event.pointerId) {
          return;
        }

        const deltaX = point.x - dragState.startPointer.x;
        const deltaY = point.y - dragState.startPointer.y;

        setTransform({
          ...dragState.startTransform,
          x: dragState.startTransform.x + deltaX,
          y: dragState.startTransform.y + deltaY,
        });
      }
    },
    [minScale, maxScale]
  );

  const cleanupPointer = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const target = event.currentTarget;
      if (typeof target.hasPointerCapture === "function" && target.hasPointerCapture(event.pointerId)) {
        try {
          target.releasePointerCapture(event.pointerId);
        } catch {
          /* Pointer is already released. */
        }
      }

      activePointersRef.current.delete(event.pointerId);

      const pointerCount = activePointersRef.current.size;

      if (pointerCount < 2) {
        endPinch();
      }

      if (pointerCount === 1) {
        const [remainingPointerId, remainingPoint] = Array.from(
          activePointersRef.current.entries()
        )[0];

        dragRef.current = {
          pointerId: remainingPointerId,
          startPointer: remainingPoint,
          startTransform: transform,
        };

        setIsDragging(true);
      } else if (pointerCount === 0) {
        dragRef.current = null;
        setIsDragging(false);
      }
    },
    [transform, endPinch]
  );

  const resetView = useCallback(() => {
    activePointersRef.current.clear();
    dragRef.current = null;
    pinchRef.current = null;
    setIsDragging(false);
    setIsPinching(false);

    setTransform({
      scale: initialScale,
      x: 0,
      y: 0,
    });
  }, [initialScale]);

  const fitView = useCallback(() => {
    const container = containerRef.current;
    const content = contentRef.current;
    if (!container || !content) return;

    const viewportWidth = container.clientWidth;
    const viewportHeight = container.clientHeight;
    const contentWidth = content.offsetWidth;
    const contentHeight = content.offsetHeight;
    if (viewportWidth <= 0 || viewportHeight <= 0 || contentWidth <= 0 || contentHeight <= 0) {
      return;
    }

    activePointersRef.current.clear();
    dragRef.current = null;
    pinchRef.current = null;
    setIsDragging(false);
    setIsPinching(false);

    const scale = clamp(
      Math.min(viewportWidth / contentWidth, viewportHeight / contentHeight),
      minScale,
      maxScale,
    );
    setTransform({
      scale,
      x: (viewportWidth - contentWidth * scale) / 2,
      y: (viewportHeight - contentHeight * scale) / 2,
    });
  }, [minScale, maxScale]);

  const seenFitToken = useRef(fitToken);
  useEffect(() => {
    if (fitToken === seenFitToken.current) return;
    seenFitToken.current = fitToken;
    setFullScreen(true);
  }, [fitToken, setFullScreen]);

  const wasFullScreen = useRef(false);
  const transformRef = useRef(transform);
  transformRef.current = transform;
  const restoreTransform = useRef<TransformState | null>(null);
  useLayoutEffect(() => {
    if (fullScreen && !wasFullScreen.current) {
      restoreTransform.current = transformRef.current;
      fitView();
    } else if (!fullScreen && wasFullScreen.current && restoreTransform.current) {
      setTransform(restoreTransform.current);
      restoreTransform.current = null;
    }
    wasFullScreen.current = fullScreen;
  }, [fullScreen, fitView]);

  useEffect(() => {
    if (!fullScreen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") setFullScreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullScreen, setFullScreen]);

  const percent = useMemo(() => Math.round(transform.scale * 100), [transform.scale]);

  return (
    <div
      className={
        fullScreen
          ? "fixed inset-0 z-[80] flex h-[100dvh] w-screen flex-col bg-white"
          : "flex min-h-0 w-full flex-1 flex-col"
      }
      style={
        fullScreen
          ? {
              paddingTop: "env(safe-area-inset-top)",
              paddingBottom: "env(safe-area-inset-bottom)",
            }
          : undefined
      }
      data-testid="pan-zoom-frame"
      data-fullscreen={fullScreen ? "true" : "false"}
    >
      <div className="flex items-center justify-between border-b border-border px-4 py-2">
        <div className="text-xs text-muted-foreground">
          Zoom: {percent}% {isPinching ? "• Pinching" : ""}
        </div>

        <div className="flex items-center gap-2">
          {frameActions}
          <button
            type="button"
            onClick={() => setFullScreen(!fullScreen)}
            className="rounded-md border border-border px-2 py-1 text-xs text-foreground hover:bg-muted"
          >
            {fullScreen ? "Exit full view" : "Full view"}
          </button>
          <button
            type="button"
            onClick={resetView}
            className="rounded-md border border-border px-2 py-1 text-xs text-foreground hover:bg-muted"
          >
            Reset view
          </button>
        </div>
      </div>

      {toolbar ? <div className="shrink-0">{toolbar}</div> : null}

      <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        ref={containerRef}
        className={`relative flex-1 overflow-hidden bg-muted/40 touch-none ${
          isPinching ? "cursor-zoom-in" : isDragging ? "cursor-grabbing" : "cursor-grab"
        }`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={cleanupPointer}
        onPointerCancel={cleanupPointer}
        data-testid="pan-zoom-container"
      >
        <div
          ref={contentRef}
          className={
            fillViewport
              ? "absolute inset-0 will-change-transform"
              : "absolute left-0 top-0 will-change-transform"
          }
          style={{
            transform: `translate(${transform.x}px, ${transform.y}px) scale(${transform.scale})`,
            transformOrigin: "0 0",
          }}
          data-testid="pan-zoom-content"
        >
          {children}
        </div>
      </div>
      {overlay ? (
        <div
          className="pointer-events-none absolute inset-0 z-30 p-3"
          data-testid="pan-zoom-overlay"
        >
          <div
            className="pointer-events-auto ml-auto flex max-h-full w-full max-w-md flex-col"
            onPointerDown={stopPanZoom}
            onPointerMove={stopPanZoom}
            onPointerUp={stopPanZoom}
            onWheel={stopPanZoom}
          >
            {overlay}
          </div>
        </div>
      ) : null}
      </div>
    </div>
  );
}
