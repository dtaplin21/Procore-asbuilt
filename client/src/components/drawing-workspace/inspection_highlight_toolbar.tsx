import { Eraser, Highlighter, Save } from "lucide-react";

import { Button } from "@/components/ui/button";
import { HIGHLIGHT_COLORS } from "@/lib/inspection_highlight";

export interface InspectionHighlightToolbarProps {
  armed: boolean;
  color: string;
  unsavedCount: number;
  saving: boolean;
  onToggleArmed: () => void;
  onColor: (color: string) => void;
  onUndo: () => void;
  onSave: () => void;
}

export function InspectionHighlightToolbar({
  armed,
  color,
  unsavedCount,
  saving,
  onToggleArmed,
  onColor,
  onUndo,
  onSave,
}: InspectionHighlightToolbarProps) {
  return (
    <div
      className="sticky top-0 z-30 flex flex-col gap-3 border-b bg-white px-4 py-3"
      data-testid="inspection-highlight-toolbar"
    >
      <p className="text-sm text-slate-600">
        Choose a color, then drag a finger across the sheet. Save marks that area inspected.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          size="lg"
          variant={armed ? "default" : "outline"}
          className="min-h-12 min-w-12 touch-manipulation px-4 text-base"
          aria-pressed={armed}
          data-testid="highlight-arm-button"
          onClick={onToggleArmed}
        >
          <Highlighter className="mr-2 h-5 w-5" />
          {armed ? "Highlighting" : "Highlight"}
        </Button>
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Highlight color">
          {HIGHLIGHT_COLORS.map((swatch) => {
            const selected = color === swatch.value;
            return (
              <button
                key={swatch.id}
                type="button"
                aria-label={swatch.name}
                aria-pressed={selected}
                data-testid={`highlight-color-${swatch.id}`}
                className="h-12 w-12 touch-manipulation rounded-full border-2 shadow-sm"
                style={{
                  backgroundColor: swatch.value,
                  borderColor: selected ? "#0f172a" : "transparent",
                  outline: selected ? "2px solid #0f172a" : "none",
                  outlineOffset: 2,
                }}
                onClick={() => onColor(swatch.value)}
              />
            );
          })}
        </div>
        <Button
          type="button"
          size="lg"
          variant="outline"
          className="min-h-12 touch-manipulation px-4 text-base"
          data-testid="highlight-undo-button"
          disabled={unsavedCount === 0 || saving}
          onClick={onUndo}
        >
          <Eraser className="mr-2 h-5 w-5" />
          Undo
        </Button>
        <Button
          type="button"
          size="lg"
          className="min-h-12 touch-manipulation px-4 text-base"
          data-testid="highlight-save-button"
          disabled={unsavedCount === 0 || saving}
          onClick={onSave}
        >
          <Save className="mr-2 h-5 w-5" />
          {saving ? "Saving…" : "Save inspected area"}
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
