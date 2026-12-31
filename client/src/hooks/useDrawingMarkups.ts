import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "@/hooks/use-toast";
import { getErrorMessage } from "@/lib/errors";
import * as api from "@/lib/api/markups";
import type { DrawingMarkup, MarkupSummaryRow, NewMarkup } from "../types/drawing_markup";

export function useDrawingMarkups(
  drawingId: number | null,
  page: number,
  opts: api.ApiOptions & { inspectionRunId?: number | null } = {},
) {
  const [markups, setMarkups] = useState<DrawingMarkup[]>([]);
  const [summary, setSummary] = useState<MarkupSummaryRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const optsRef = useRef(opts);
  optsRef.current = opts;
  const inspectionRunId = opts.inspectionRunId ?? null;

  const reload = useCallback(async () => {
    if (drawingId == null) return;
    setLoading(true);
    try {
      const [rows, sums] = await Promise.all([
        api.listMarkups(optsRef.current, drawingId, page, optsRef.current.inspectionRunId),
        api.markupSummary(optsRef.current, drawingId, page, optsRef.current.inspectionRunId),
      ]);
      setMarkups(Array.isArray(rows) ? rows : []);
      setSummary(Array.isArray(sums) ? sums : []);
      setError(null);
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }, [drawingId, page, inspectionRunId]);

  useEffect(() => {
    setMarkups([]);
    setSummary([]);
    void reload();
  }, [reload]);

  /** Each write reloads from the server, so the screen shows what was saved and not what was drawn. */
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | null> => {
    try {
      const out = await fn();
      try {
        await reload();
      } catch (reloadError) {
        // The write already landed. A failed refresh must not look like a failed save.
        setError(reloadError);
      }
      return out;
    } catch (e) {
      const message = getErrorMessage(e, "Could not save markup");
      setError(e);
      toast({ title: "Could not save markup", description: message, variant: "destructive" });
      return null;
    }
  }, [reload]);

  const create = useCallback((body: NewMarkup) => drawingId == null ? Promise.resolve(null) : run(() => api.createMarkup(optsRef.current, drawingId, body)), [drawingId, run]);
  const createMany = useCallback((bodies: NewMarkup[]) => drawingId == null ? Promise.resolve(null) : run(() => api.createMarkups(optsRef.current, drawingId, bodies)), [drawingId, run]);
  const update = useCallback((id: number, changes: Parameters<typeof api.patchMarkup>[2]) => run(() => api.patchMarkup(optsRef.current, id, changes, optsRef.current.inspectionRunId)), [run]);
  const replacePieces = useCallback((id: number, pieces: NewMarkup["points"][]) => run(() => api.replaceMarkupPieces(optsRef.current, id, pieces, optsRef.current.inspectionRunId)), [run]);
  const remove = useCallback((id: number) => run(() => api.deleteMarkup(optsRef.current, id, optsRef.current.inspectionRunId)), [run]);

  return { markups, summary, loading, error, reload, create, createMany, update, replacePieces, remove };
}
