import { Eraser, Highlighter, Save, Undo2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DEFAULT_HIGHLIGHT_THICKNESS,
  HIGHLIGHT_COLORS,
  HIGHLIGHT_THICKNESSES,
  type HighlightThickness,
} from "@/lib/inspection_highlight";

export interface InspectionHighlightToolbarProps {
  armed: boolean;
  erasing?: boolean;
  color: string;
  thickness?: HighlightThickness;
  /** Highlighting is only allowed in full screen mode. */
  fullScreen?: boolean;
  /** Highlighting stays locked until a run for the open drawing is selected. */
  inspectionSelected?: boolean;
  unsavedCount: number;
  hasAnyHighlights?: boolean;
  saving: boolean;
  onToggleArmed: () => void;
  onToggleErasing?: () => void;
  onColor: (color: string) => void;
  onThickness?: (thickness: HighlightThickness) => void;
  onUndo: () => void;
  onSave: () => void;
}

export function InspectionHighlightToolbar({
  armed,
  erasing = false,
  color,
  thickness = DEFAULT_HIGHLIGHT_THICKNESS,
  fullScreen = true,
  inspectionSelected = true,
  unsavedCount,
  hasAnyHighlights = unsavedCount > 0,
  saving,
  onToggleArmed,
  onToggleErasing,
  onColor,
  onThickness,
  onUndo,
  onSave,
}: InspectionHighlightToolbarProps) {
  const locked = !fullScreen || saving || !inspectionSelected;

  return (
    <div
      className="sticky top-0 z-30 flex flex-col gap-2 border-b bg-white px-4 py-2.5"
      data-testid="inspection-highlight-toolbar"
    >
      <p className="text-xs text-slate-600 sm:text-sm">
        {!inspectionSelected
          ? "Select an inspection for this drawing before highlighting."
          : !fullScreen
          ? "Open Full view to highlight or erase on the drawing."
          : erasing
            ? "Erase mode: tap or drag across any highlight to remove it."
            : "Choose a color and thickness, trace across the sheet, then press Save to record the inspection."}
      </p>
      <div className="flex flex-wrap items-center gap-2 sm:gap-3">
        <Button
          type="button"
          size="lg"
          variant={fullScreen && armed && !erasing ? "default" : "outline"}
          className="min-h-11 min-w-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
          aria-pressed={fullScreen && armed && !erasing}
          data-testid="highlight-arm-button"
          disabled={locked}
          onClick={onToggleArmed}
        >
          <Highlighter className="mr-2 h-5 w-5" />
          {fullScreen && armed && !erasing ? "Highlighting" : "Highlight"}
        </Button>

        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Highlight color">
          {HIGHLIGHT_COLORS.map((swatch) => {
            const selected = color === swatch.value && !erasing;
            return (
              <button
                key={swatch.id}
                type="button"
                aria-label={swatch.name}
                aria-pressed={selected}
                data-testid={`highlight-color-${swatch.id}`}
                className="h-10 w-10 touch-manipulation rounded-full border-2 shadow-sm disabled:opacity-40 sm:h-12 sm:w-12"
                style={{
                  backgroundColor: swatch.value,
                  borderColor: selected ? "#0f172a" : "transparent",
                  outline: selected ? "2px solid #0f172a" : "none",
                  outlineOffset: 2,
                }}
                disabled={locked}
                onClick={() => onColor(swatch.value)}
              />
            );
          })}
        </div>

        {onThickness ? (
          <div
            className="flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1"
            role="group"
            aria-label="Highlight thickness"
            data-testid="highlight-thickness-group"
          >
            {HIGHLIGHT_THICKNESSES.map((opt) => {
              const selected = thickness === opt.width;
              return (
                <button
                  key={opt.id}
                  type="button"
                  title={opt.label}
                  aria-label={`${opt.label} highlight`}
                  aria-pressed={selected}
                  data-testid={`highlight-thickness-${opt.id}`}
                  disabled={locked}
                  onClick={() => onThickness(opt.width)}
                  className={`flex h-9 w-9 touch-manipulation items-center justify-center rounded-md transition disabled:opacity-40 ${
                    selected
                      ? "bg-slate-900 text-white shadow-sm"
                      : "text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  <span
                    className="block w-5 rounded-full"
                    style={{
                      height: Math.max(2, Math.round(opt.width * 0.7)),
                      backgroundColor: selected ? "#ffffff" : color,
                    }}
                  />
                </button>
              );
            })}
          </div>
        ) : null}

        {onToggleErasing ? (
          <Button
            type="button"
            size="lg"
            variant={fullScreen && erasing ? "destructive" : "outline"}
            className="min-h-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
            aria-pressed={fullScreen && erasing}
            data-testid="highlight-erase-button"
            disabled={!fullScreen || !inspectionSelected || !hasAnyHighlights || saving}
            onClick={onToggleErasing}
          >
            <Eraser className="mr-2 h-5 w-5" />
            {fullScreen && erasing ? "Erasing" : "Erase"}
          </Button>
        ) : null}

        <Button
          type="button"
          size="lg"
          variant="outline"
          className="min-h-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
          data-testid="highlight-undo-button"
          disabled={!fullScreen || !inspectionSelected || unsavedCount === 0 || saving}
          onClick={onUndo}
        >
          <Undo2 className="mr-2 h-5 w-5" />
          Undo
        </Button>

        <Button
          type="button"
          size="lg"
          className="min-h-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
          data-testid="highlight-save-button"
          disabled={!fullScreen || !inspectionSelected || unsavedCount === 0 || saving}
          onClick={onSave}
        >
          <Save className="mr-2 h-5 w-5" />
          {saving ? "Saving…" : "Save"}
        </Button>

        {unsavedCount > 0 ? (
          <span className="text-sm text-slate-500" data-testid="highlight-unsaved-count">
            {unsavedCount} unsaved {unsavedCount === 1 ? "stroke" : "strokes"}
          </span>
        ) : null}
      </div>
    </div>
  );
}
