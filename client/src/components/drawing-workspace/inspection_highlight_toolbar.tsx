import { Eraser, Highlighter, Save, Undo2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { HIGHLIGHT_COLORS } from "@/lib/inspection_highlight";

export interface InspectionHighlightToolbarProps {
  armed: boolean;
  erasing?: boolean;
  color: string;
  unsavedCount: number;
  hasAnyHighlights?: boolean;
  saving: boolean;
  onToggleArmed: () => void;
  onToggleErasing?: () => void;
  onColor: (color: string) => void;
  onUndo: () => void;
  onSave: () => void;
}

export function InspectionHighlightToolbar({
  armed,
  erasing = false,
  color,
  unsavedCount,
  hasAnyHighlights = unsavedCount > 0,
  saving,
  onToggleArmed,
  onToggleErasing,
  onColor,
  onUndo,
  onSave,
}: InspectionHighlightToolbarProps) {
  return (
    <div
      className="sticky top-0 z-30 flex flex-col gap-2 border-b bg-white px-4 py-2.5"
      data-testid="inspection-highlight-toolbar"
    >
      <p className="text-xs text-slate-600 sm:text-sm">
        {erasing
          ? "Erase mode: tap or drag across any highlight to remove it."
          : "Choose a color, trace across the sheet, then press Save to record the inspection."}
      </p>
      <div className="flex flex-wrap items-center gap-2 sm:gap-3">
        <Button
          type="button"
          size="lg"
          variant={armed && !erasing ? "default" : "outline"}
          className="min-h-11 min-w-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
          aria-pressed={armed && !erasing}
          data-testid="highlight-arm-button"
          disabled={saving}
          onClick={onToggleArmed}
        >
          <Highlighter className="mr-2 h-5 w-5" />
          {armed && !erasing ? "Highlighting" : "Highlight"}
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
                className="h-10 w-10 touch-manipulation rounded-full border-2 shadow-sm sm:h-12 sm:w-12"
                style={{
                  backgroundColor: swatch.value,
                  borderColor: selected ? "#0f172a" : "transparent",
                  outline: selected ? "2px solid #0f172a" : "none",
                  outlineOffset: 2,
                }}
                disabled={saving}
                onClick={() => onColor(swatch.value)}
              />
            );
          })}
        </div>

        {onToggleErasing ? (
          <Button
            type="button"
            size="lg"
            variant={erasing ? "destructive" : "outline"}
            className="min-h-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
            aria-pressed={erasing}
            data-testid="highlight-erase-button"
            disabled={!hasAnyHighlights || saving}
            onClick={onToggleErasing}
          >
            <Eraser className="mr-2 h-5 w-5" />
            {erasing ? "Erasing" : "Erase"}
          </Button>
        ) : null}

        <Button
          type="button"
          size="lg"
          variant="outline"
          className="min-h-11 touch-manipulation px-3.5 text-sm sm:min-h-12 sm:px-4 sm:text-base"
          data-testid="highlight-undo-button"
          disabled={unsavedCount === 0 || saving}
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
          disabled={unsavedCount === 0 || saving}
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
