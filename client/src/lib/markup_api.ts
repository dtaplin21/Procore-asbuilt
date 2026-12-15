import { apiErrorFromResponse, apiFetch } from "@/lib/api/http";
import { ApiError } from "@/lib/errors";
import type { DrawingMarkup, MarkupSummaryRow, NewMarkup, Pt } from "../types/drawing_markup";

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
  // Production SPA (Vercel) must hit the API host via VITE_API_BASE_URL — same as requestJson.
  return apiUrl(path);
}

async function call<T>(opts: ApiOptions, path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (opts.userName) headers["X-Procore-User"] = opts.userName;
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
    const err = await apiErrorFromResponse(res);
    throw new MarkupApiError(err.message, {
      status: err.status,
      code: err.code,
      details: err.details,
      requestId: err.requestId,
    });
  }
  return (await res.json()) as T;
}

async function callArray<T>(opts: ApiOptions, path: string, init?: RequestInit): Promise<T[]> {
  const body = await call<unknown>(opts, path, init);
  if (!Array.isArray(body)) {
    throw new MarkupApiError("Expected a JSON array from markup API", {
      status: 200,
      code: "INVALID_RESPONSE",
    });
  }
  return body as T[];
}

export const listMarkups = (o: ApiOptions, drawingId: number, page?: number) =>
  callArray<DrawingMarkup>(o, `/api/drawings/${drawingId}/markups${page ? `?page=${page}` : ""}`);

export const markupSummary = (o: ApiOptions, drawingId: number, page?: number) =>
  callArray<MarkupSummaryRow>(o, `/api/drawings/${drawingId}/markups/summary${page ? `?page=${page}` : ""}`);

export const createMarkup = (o: ApiOptions, drawingId: number, body: NewMarkup) =>
  call<DrawingMarkup>(o, `/api/drawings/${drawingId}/markups`, {
    method: "POST",
    body: JSON.stringify({
      page: body.page, kind: body.kind, points: body.points, label: body.label ?? null,
      inspection_type: body.inspectionType ?? null, status: body.status ?? null, color: body.color ?? null,
    }),
  });

export const patchMarkup = (
  o: ApiOptions, id: number,
  changes: { points?: Pt[]; label?: string | null; inspectionType?: string | null; status?: string | null; color?: string | null },
) => {
  const body: Record<string, unknown> = {};
  if (changes.points !== undefined) body.points = changes.points;
  if (changes.label !== undefined) body.label = changes.label;
  if (changes.inspectionType !== undefined) body.inspection_type = changes.inspectionType;
  if (changes.status !== undefined) body.status = changes.status;
  if (changes.color !== undefined) body.color = changes.color;
  return call<DrawingMarkup>(o, `/api/markups/${id}`, { method: "PATCH", body: JSON.stringify(body) });
};

export const deleteMarkup = (o: ApiOptions, id: number) => call<void>(o, `/api/markups/${id}`, { method: "DELETE" });
