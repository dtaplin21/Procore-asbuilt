import { CheckCircle2, X, XCircle } from "lucide-react";

import { parseInspectionHighlightLabel } from "@/lib/inspection_highlight";
import type { DrawingMarkup } from "@/types/drawing_markup";

export interface InspectionHighlightBannerProps {
  markup: DrawingMarkup;
  onClose: () => void;
}

export function InspectionHighlightBanner({
  markup,
  onClose,
}: InspectionHighlightBannerProps) {
  const parsed = parseInspectionHighlightLabel(markup.label);
  const status = markup.status ?? null;
  const isPassed = status === "Passed";
  const isFailed = status === "Failed";
  const color = markup.color ?? "#22C55E";

  return (
    <div
      role="region"
      aria-label="Inspection highlight details"
      data-testid="inspection-highlight-banner"
      className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 bg-slate-50 px-4 py-3 text-sm shadow-sm"
    >
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span
          aria-hidden="true"
          className="mt-1 h-4 w-4 shrink-0 rounded-full border border-slate-900/20 shadow-sm"
          style={{ backgroundColor: color }}
        />
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="font-semibold text-slate-900"
              data-testid="highlight-banner-inspection-number"
            >
              {parsed?.inspectionNumber
                ? `Inspection #${parsed.inspectionNumber}`
                : `Inspected area #${markup.id}`}
            </span>

            {status ? (
              <span
                data-testid="highlight-banner-status"
                className={
                  isPassed
                    ? "inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800"
                    : isFailed
                      ? "inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-800"
                      : "inline-flex items-center gap-1 rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-semibold text-slate-800"
                }
              >
                {isPassed ? <CheckCircle2 className="h-3.5 w-3.5" /> : null}
                {isFailed ? <XCircle className="h-3.5 w-3.5" /> : null}
                {status}
              </span>
            ) : null}
          </div>

          <p
            className="whitespace-pre-wrap text-slate-700"
            data-testid="highlight-banner-notes"
          >
            {parsed?.notes ? parsed.notes : "No inspection notes recorded."}
          </p>
        </div>
      </div>

      <button
        type="button"
        aria-label="Close highlight details"
        data-testid="highlight-info-banner-close"
        onClick={onClose}
        className="rounded-md p-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-900"
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}
