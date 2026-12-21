import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  RefreshCw,
  X,
  XCircle,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  type InspectionDiscrepancy,
  type InspectionProcoreLink,
  isSafeHttpUrl,
} from "@/lib/api/procore_inspection_links";
import { parseInspectionHighlightLabel } from "@/lib/inspection_highlight";
import type { DrawingMarkup } from "@/types/drawing_markup";

export interface InspectionHighlightBannerProps {
  markup: DrawingMarkup;
  procoreLink?: InspectionProcoreLink | null;
  discrepancies?: InspectionDiscrepancy[];
  onDismissDiscrepancy?: (discrepancyId: number) => void;
  syncingProcore?: boolean;
  procoreSyncError?: string | null;
  onSyncProcore?: () => void;
  onClose: () => void;
  /** `card` floats over the drawing; `banner` spans the top of the viewer. */
  variant?: "banner" | "card";
}

export function InspectionHighlightBanner({
  markup,
  procoreLink = null,
  discrepancies = [],
  onDismissDiscrepancy,
  syncingProcore = false,
  procoreSyncError = null,
  onSyncProcore,
  onClose,
  variant = "banner",
}: InspectionHighlightBannerProps) {
  const parsed = parseInspectionHighlightLabel(markup.label);
  const status = markup.status ?? null;
  const isPassed = status === "Passed";
  const isFailed = status === "Failed";
  const color = markup.color ?? "#22C55E";
  const hasProcoreUrl =
    procoreLink?.matchStatus === "matched" && isSafeHttpUrl(procoreLink.procoreUrl);

  return (
    <div
      role="region"
      aria-label="Inspection highlight details"
      data-testid="inspection-highlight-banner"
      data-variant={variant}
      className={
        variant === "card"
          ? "flex max-h-full items-start justify-between gap-3 overflow-y-auto rounded-xl border border-slate-200 bg-white/95 px-4 py-3 text-sm shadow-xl backdrop-blur"
          : "flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 bg-slate-50 px-4 py-3 text-sm shadow-sm"
      }
    >
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span
          aria-hidden="true"
          className="mt-1 h-4 w-4 shrink-0 rounded-full border border-slate-900/20 shadow-sm"
          style={{ backgroundColor: color }}
        />
        <div className="min-w-0 flex-1 space-y-1.5">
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

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {hasProcoreUrl && procoreLink ? (
              <Button
                asChild
                size="sm"
                data-testid="procore-view-button"
                className="min-h-9 touch-manipulation"
              >
                <a
                  href={procoreLink.procoreUrl!}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <ExternalLink className="mr-1.5 h-4 w-4" />
                  Procore view
                </a>
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled
                data-testid="procore-view-button"
                className="min-h-9 touch-manipulation"
                title={
                  procoreLink?.matchReason ||
                  "Waiting for Procore AI sync to match this inspection number."
                }
              >
                <ExternalLink className="mr-1.5 h-4 w-4" />
                Procore view
              </Button>
            )}

            {onSyncProcore ? (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                data-testid="procore-sync-now-button"
                disabled={syncingProcore}
                onClick={onSyncProcore}
                className="min-h-9 touch-manipulation text-xs text-slate-600"
              >
                <RefreshCw
                  className={`mr-1.5 h-3.5 w-3.5 ${syncingProcore ? "animate-spin" : ""}`}
                />
                {syncingProcore ? "Syncing Procore…" : "Refresh Procore link"}
              </Button>
            ) : null}

            {hasProcoreUrl && procoreLink?.procoreInspectionName ? (
              <span
                className="text-xs text-slate-500"
                data-testid="procore-match-summary"
              >
                Linked to {procoreLink.procoreInspectionName}
                {procoreLink.matchMethod === "ai_agent"
                  ? " (AI match)"
                  : procoreLink.matchMethod === "rag_lexical_fallback"
                    ? " (lexical fallback)"
                    : procoreLink.matchMethod === "rag_disambiguated"
                      ? " (RAG match)"
                      : null}
              </span>
            ) : !hasProcoreUrl && procoreLink?.matchReason ? (
              <span
                className="text-xs text-slate-500"
                data-testid="procore-unmatched-reason"
              >
                {procoreLink.matchReason}
              </span>
            ) : null}
          </div>

          {discrepancies.length > 0 ? (
            <div className="space-y-1.5 pt-1" data-testid="highlight-discrepancy-alerts">
              {discrepancies.map((item) => (
                <div
                  key={item.id}
                  role="alert"
                  data-testid={`discrepancy-alert-${item.discrepancyType}`}
                  className={
                    item.severity === "high"
                      ? "flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-2.5 py-1.5 text-xs text-red-900"
                      : "flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-900"
                  }
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold">{item.title}</div>
                    <div className="text-[11px] opacity-90">{item.details}</div>
                  </div>
                  {onDismissDiscrepancy ? (
                    <button
                      type="button"
                      data-testid={`dismiss-discrepancy-${item.id}`}
                      onClick={() => onDismissDiscrepancy(item.id)}
                      className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium underline hover:opacity-80"
                    >
                      Dismiss
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}

          {procoreSyncError ? (
            <p
              role="alert"
              data-testid="procore-sync-error"
              className="rounded border border-red-200 bg-red-50 px-2.5 py-1 text-xs text-red-800"
            >
              {procoreSyncError}
            </p>
          ) : null}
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
