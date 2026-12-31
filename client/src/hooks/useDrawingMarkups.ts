import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "@/hooks/use-toast";
import { getErrorMessage } from "@/lib/errors";
import * as api from "@/lib/api/markups";
import type { DrawingMarkup, MarkupSummaryRow, NewMarkup } from "../types/drawing_markup";

type MarkupScope = {
  drawingId: number | null;
  page: number;
  inspectionType: string | null;
};

function sameScope(left: MarkupScope, right: MarkupScope): boolean {
  return (
    left.drawingId === right.drawingId &&
    left.page === right.page &&
    left.inspectionType === right.inspectionType
  );
}

export function useDrawingMarkups(
  drawingId: number | null,
  page: number,
  opts: api.ApiOptions & {
    inspectionRunId?: number | null;
    inspectionType?: string | null;
  } = {},
) {
  const [markups, setMarkups] = useState<DrawingMarkup[]>([]);
  const [summary, setSummary] = useState<MarkupSummaryRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const optsRef = useRef(opts);
  optsRef.current = opts;
  const inspectionRunId = opts.inspectionRunId ?? null;
  const inspectionType = opts.inspectionType ?? null;
  const scopeRef = useRef<MarkupScope>({ drawingId, page, inspectionType });
  scopeRef.current = { drawingId, page, inspectionType };
  const requestSeq = useRef(0);
  const reloadRef = useRef<() => Promise<void>>(async () => {});

  const reload = useCallback(async () => {
    if (drawingId == null) return;
    const requested: MarkupScope = { drawingId, page, inspectionType };
    if (!sameScope(scopeRef.current, requested)) {
      return;
    }
    const seq = ++requestSeq.current;
    const requestedRunId = inspectionRunId;
    setLoading(true);
    try {
      const [rows, sums] = await Promise.all([
        api.listMarkups(
          optsRef.current,
          requested.drawingId as number,
          requested.page,
          requestedRunId,
          requested.inspectionType,
        ),
        api.markupSummary(
          optsRef.current,
          requested.drawingId as number,
          requested.page,
          requestedRunId,
          requested.inspectionType,
        ),
      ]);
      if (seq !== requestSeq.current || !sameScope(scopeRef.current, requested)) {
        return;
      }
      setMarkups(Array.isArray(rows) ? rows : []);
      setSummary(Array.isArray(sums) ? sums : []);
      setError(null);
    } catch (e) {
      if (seq !== requestSeq.current || !sameScope(scopeRef.current, requested)) {
        return;
      }
      setError(e);
    } finally {
      if (seq === requestSeq.current && sameScope(scopeRef.current, requested)) {
        setLoading(false);
      }
    }
  }, [drawingId, page, inspectionRunId, inspectionType]);

  reloadRef.current = reload;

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
        await reloadRef.current();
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
  }, []);

  const create = useCallback((body: NewMarkup) => drawingId == null ? Promise.resolve(null) : run(() => api.createMarkup(optsRef.current, drawingId, body)), [drawingId, run]);
  const createMany = useCallback((bodies: NewMarkup[]) => drawingId == null ? Promise.resolve(null) : run(() => api.createMarkups(optsRef.current, drawingId, bodies)), [drawingId, run]);
  const update = useCallback((id: number, changes: Parameters<typeof api.patchMarkup>[2]) => {
    const type = optsRef.current.inspectionType ?? null;
    return run(() => api.patchMarkup(optsRef.current, id, changes, null, type));
  }, [run]);
  const replacePieces = useCallback((id: number, pieces: NewMarkup["points"][]) => {
    const type = optsRef.current.inspectionType ?? null;
    return run(() => api.replaceMarkupPieces(optsRef.current, id, pieces, null, type));
  }, [run]);
  const remove = useCallback((id: number) => {
    const type = optsRef.current.inspectionType ?? null;
    return run(() => api.deleteMarkup(optsRef.current, id, null, type));
  }, [run]);

  return { markups, summary, loading, error, reload, create, createMany, update, replacePieces, remove };
}
