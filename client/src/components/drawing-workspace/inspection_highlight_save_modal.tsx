import { useEffect, useState } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { CheckCircle2, X, XCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  type InspectionHighlightFormErrors,
  type InspectionHighlightMetadata,
  type InspectionHighlightResult,
  validateInspectionHighlightForm,
} from "@/lib/inspection_highlight";

export interface InspectionHighlightSaveModalProps {
  open: boolean;
  strokeCount: number;
  saving: boolean;
  error: string | null;
  onOpenChange: (open: boolean) => void;
  onSubmit: (metadata: InspectionHighlightMetadata) => Promise<boolean>;
}

export function InspectionHighlightSaveModal({
  open,
  strokeCount,
  saving,
  error,
  onOpenChange,
  onSubmit,
}: InspectionHighlightSaveModalProps) {
  const [inspectionNumber, setInspectionNumber] = useState("");
  const [result, setResult] = useState<InspectionHighlightResult | null>(null);
  const [notes, setNotes] = useState("");
  const [fieldErrors, setFieldErrors] = useState<InspectionHighlightFormErrors>({});

  useEffect(() => {
    if (!open) {
      setFieldErrors({});
    }
  }, [open]);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;

    const errors = validateInspectionHighlightForm({
      inspectionNumber,
      result,
      notes,
    });
    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      return;
    }

    setFieldErrors({});
    const ok = await onSubmit({
      inspectionNumber: inspectionNumber.trim(),
      result: result as InspectionHighlightResult,
      notes: notes.trim(),
    });
    if (ok) {
      setInspectionNumber("");
      setResult(null);
      setNotes("");
      setFieldErrors({});
      onOpenChange(false);
    }
  }

  return (
    <DialogPrimitive.Root
      open={open}
      onOpenChange={(nextOpen) => {
        if (saving && !nextOpen) return;
        onOpenChange(nextOpen);
      }}
    >
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-[100] bg-black/70" />
        <DialogPrimitive.Content
          data-testid="inspection-highlight-save-modal"
          className="fixed left-1/2 top-1/2 z-[101] grid w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl border bg-white p-6 shadow-xl"
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <DialogPrimitive.Title className="text-lg font-semibold text-slate-900">
                Save inspection highlight
              </DialogPrimitive.Title>
              <DialogPrimitive.Description className="mt-1 text-sm text-slate-600">
                Record inspection details for {strokeCount} highlighted{" "}
                {strokeCount === 1 ? "area" : "areas"}.
              </DialogPrimitive.Description>
            </div>
            <DialogPrimitive.Close
              type="button"
              aria-label="Close"
              disabled={saving}
              className="rounded-md p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-50"
            >
              <X className="h-5 w-5" />
            </DialogPrimitive.Close>
          </div>

          <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
            {error ? (
              <div
                role="alert"
                data-testid="inspection-save-error"
                className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
              >
                {error}
              </div>
            ) : null}

            <div className="flex flex-col gap-1.5">
              <label
                htmlFor="inspection-number-input"
                className="text-sm font-medium text-slate-900"
              >
                Inspection number <span className="text-red-600">*</span>
              </label>
              <Input
                id="inspection-number-input"
                data-testid="inspection-number-input"
                type="text"
                required
                placeholder="e.g. INS-1042"
                value={inspectionNumber}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.inspectionNumber)}
                onChange={(event) => {
                  setInspectionNumber(event.target.value);
                  if (fieldErrors.inspectionNumber) {
                    setFieldErrors((prev) => ({ ...prev, inspectionNumber: undefined }));
                  }
                }}
              />
              {fieldErrors.inspectionNumber ? (
                <p role="alert" className="text-xs text-red-600" data-testid="inspection-number-error">
                  {fieldErrors.inspectionNumber}
                </p>
              ) : null}
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="text-sm font-medium text-slate-900">
                Pass or Fail <span className="text-red-600">*</span>
              </span>
              <div
                role="group"
                aria-label="Inspection result"
                className="grid grid-cols-2 gap-3"
              >
                <Button
                  type="button"
                  size="lg"
                  variant={result === "Passed" ? "default" : "outline"}
                  data-testid="inspection-result-pass"
                  aria-pressed={result === "Passed"}
                  disabled={saving}
                  className={
                    result === "Passed"
                      ? "min-h-12 bg-emerald-600 text-white hover:bg-emerald-700"
                      : "min-h-12 border-slate-300 text-slate-900 hover:bg-emerald-50"
                  }
                  onClick={() => {
                    setResult("Passed");
                    if (fieldErrors.result) {
                      setFieldErrors((prev) => ({ ...prev, result: undefined }));
                    }
                  }}
                >
                  <CheckCircle2 className="mr-2 h-5 w-5" />
                  Pass
                </Button>
                <Button
                  type="button"
                  size="lg"
                  variant={result === "Failed" ? "destructive" : "outline"}
                  data-testid="inspection-result-fail"
                  aria-pressed={result === "Failed"}
                  disabled={saving}
                  className={
                    result === "Failed"
                      ? "min-h-12"
                      : "min-h-12 border-slate-300 text-slate-900 hover:bg-red-50"
                  }
                  onClick={() => {
                    setResult("Failed");
                    if (fieldErrors.result) {
                      setFieldErrors((prev) => ({ ...prev, result: undefined }));
                    }
                  }}
                >
                  <XCircle className="mr-2 h-5 w-5" />
                  Fail
                </Button>
              </div>
              {fieldErrors.result ? (
                <p role="alert" className="text-xs text-red-600" data-testid="inspection-result-error">
                  {fieldErrors.result}
                </p>
              ) : null}
            </div>

            <div className="flex flex-col gap-1.5">
              <label
                htmlFor="inspection-notes-input"
                className="text-sm font-medium text-slate-900"
              >
                Notes <span className="text-red-600">*</span>
              </label>
              <Textarea
                id="inspection-notes-input"
                data-testid="inspection-notes-input"
                required
                rows={4}
                placeholder="Write inspection notes…"
                value={notes}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.notes)}
                onChange={(event) => {
                  setNotes(event.target.value);
                  if (fieldErrors.notes) {
                    setFieldErrors((prev) => ({ ...prev, notes: undefined }));
                  }
                }}
              />
              {fieldErrors.notes ? (
                <p role="alert" className="text-xs text-red-600" data-testid="inspection-notes-error">
                  {fieldErrors.notes}
                </p>
              ) : null}
            </div>

            <div className="mt-2 flex items-center justify-end gap-3">
              <Button
                type="button"
                variant="outline"
                data-testid="inspection-save-cancel-button"
                disabled={saving}
                onClick={() => onOpenChange(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                data-testid="inspection-save-confirm-button"
                disabled={saving}
              >
                {saving ? "Saving…" : "Save inspection"}
              </Button>
            </div>
          </form>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
