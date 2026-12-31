import { apiUrl } from "@/lib/api/base_url";
import { requestJson, toApiError, apiFetch } from "@/lib/api/http";
import { ApiError } from "@/lib/errors";
import type { DrawingMarkup, MarkupSummaryRow, NewMarkup, Pt } from "@/types/drawing_markup";

export interface ApiOptions {
  baseUrl?: string;
  /** Name sent as X-Procore-User. The server stores it as created_by. */
  userName?: string;
  fetchImpl?: typeof fetch;
}

export class MarkupApiError extends ApiError {}

function resolveMarkupUrl(opts: ApiOptions, path: string): string {
  if (opts.baseUrl != null && opts.baseUrl !== "") {
    return `${opts.baseUrl.replace(/\/+$/, "")}${path}`;
  }
  return apiUrl(path);
}

async function call<T>(opts: ApiOptions, path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (opts.userName) headers["X-Procore-User"] = opts.userName;

  if ((opts.baseUrl == null || opts.baseUrl === "") && opts.fetchImpl == null) {
    try {
      return await requestJson<T>(path, {
        ...init,
        headers: { ...headers, ...(init.headers as Record<string, string>) },
      });
    } catch (err) {
      if (err instanceof ApiError) {
        throw new MarkupApiError({
          status: err.status,
          code: err.code,
          message: err.message,
          details: err.details,
          requestId: err.requestId,
        });
      }
      throw err;
    }
  }

  const res = await apiFetch(
    resolveMarkupUrl(opts, path),
    {
      ...init,
      headers: { ...headers, ...(init.headers as Record<string, string>) },
    },
    opts.fetchImpl ?? fetch,
  );
  if (res.status === 204) return undefined as T;
  if (!res.ok) {
    const err = await toApiError(res);
    throw new MarkupApiError({
      status: err.status,
      code: err.code,
      message: err.message,
      details: err.details,
      requestId: err.requestId,
    });
  }
  return (await res.json()) as T;
}

async function callArray<T>(opts: ApiOptions, path: string, init?: RequestInit): Promise<T[]> {
  const body = await call<unknown>(opts, path, init);
  if (!Array.isArray(body)) {
    throw new MarkupApiError({
      status: 200,
      code: "INVALID_RESPONSE",
      message: "Expected a JSON array from markup API",
    });
  }
  return body as T[];
}

function markupQuery(
  page?: number,
  inspectionRunId?: number | null,
  inspectionType?: string | null,
): string {
  const params = new URLSearchParams();
  if (page) params.set("page", String(page));
  if (inspectionRunId != null) params.set("inspection_run_id", String(inspectionRunId));
  if (inspectionType) params.set("inspection_type", inspectionType);
  const query = params.toString();
  return query ? `?${query}` : "";
}

function scopeQuery(
  inspectionRunId?: number | null,
  inspectionType?: string | null,
): string {
  const params = new URLSearchParams();
  if (inspectionRunId != null) params.set("inspection_run_id", String(inspectionRunId));
  if (inspectionType) params.set("inspection_type", inspectionType);
  const query = params.toString();
  return query ? `?${query}` : "";
}

export const listMarkups = (
  o: ApiOptions,
  drawingId: number,
  page?: number,
  inspectionRunId?: number | null,
  inspectionType?: string | null,
) =>
  callArray<DrawingMarkup>(
    o,
    `/api/drawings/${drawingId}/markups${markupQuery(page, inspectionRunId, inspectionType)}`,
  );

export const markupSummary = (
  o: ApiOptions,
  drawingId: number,
  page?: number,
  inspectionRunId?: number | null,
  inspectionType?: string | null,
) =>
  callArray<MarkupSummaryRow>(
    o,
    `/api/drawings/${drawingId}/markups/summary${markupQuery(page, inspectionRunId, inspectionType)}`,
  );

function markupBody(body: NewMarkup): Record<string, unknown> {
  return {
    page: body.page,
    kind: body.kind,
    points: body.points,
    label: body.label ?? null,
    inspection_type: body.inspectionType ?? null,
    status: body.status ?? null,
    color: body.color ?? null,
    inspection_run_id: body.inspectionRunId ?? null,
    is_inspection_highlight: Boolean(body.isInspectionHighlight),
  };
}

export const createMarkup = (o: ApiOptions, drawingId: number, body: NewMarkup) =>
  call<DrawingMarkup>(o, `/api/drawings/${drawingId}/markups`, {
    method: "POST",
    body: JSON.stringify(markupBody(body)),
  });

export const createMarkups = (o: ApiOptions, drawingId: number, bodies: NewMarkup[]) =>
  callArray<DrawingMarkup>(o, `/api/drawings/${drawingId}/markups/batch`, {
    method: "POST",
    body: JSON.stringify({ markups: bodies.map(markupBody) }),
  });

export const replaceMarkupPieces = (
  o: ApiOptions,
  id: number,
  pieces: Pt[][],
  inspectionRunId?: number | null,
  inspectionType?: string | null,
) =>
  callArray<DrawingMarkup>(o, `/api/markups/${id}/pieces${scopeQuery(inspectionRunId, inspectionType)}`, {
    method: "PUT",
    body: JSON.stringify({ pieces }),
  });

export const patchMarkup = (
  o: ApiOptions, id: number,
  changes: { points?: Pt[]; label?: string | null; inspectionType?: string | null; status?: string | null; color?: string | null },
  inspectionRunId?: number | null,
  inspectionType?: string | null,
) => {
  const body: Record<string, unknown> = {};
  if (changes.points !== undefined) body.points = changes.points;
  if (changes.label !== undefined) body.label = changes.label;
  if (changes.inspectionType !== undefined) body.inspection_type = changes.inspectionType;
  if (changes.status !== undefined) body.status = changes.status;
  if (changes.color !== undefined) body.color = changes.color;
  return call<DrawingMarkup>(o, `/api/markups/${id}${scopeQuery(inspectionRunId, inspectionType)}`, { method: "PATCH", body: JSON.stringify(body) });
};

export const deleteMarkup = (
  o: ApiOptions,
  id: number,
  inspectionRunId?: number | null,
  inspectionType?: string | null,
) =>
  call<void>(o, `/api/markups/${id}${scopeQuery(inspectionRunId, inspectionType)}`, { method: "DELETE" });
