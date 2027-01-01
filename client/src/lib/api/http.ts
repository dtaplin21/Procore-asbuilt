/**
 * Shared fetch helpers for `client/src/lib/api/*` modules.
 * JSON requests set default Content-Type; multipart uploads must not (see `uploadProjectDrawing` in drawings.ts).
 */

import { Capacitor } from "@capacitor/core";

import { apiUrl } from "@/lib/api/base_url";
import { notifyAiDegraded } from "@/lib/auth_errors";
import { ApiError } from "@/lib/errors";
import { readSessionToken } from "@/lib/session_token";

type DegradedWarning = {
  code?: string;
  feature?: string;
  message?: string;
};

type RequestJsonInit = RequestInit & { timeoutMs?: number };

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

function notifyIfDegraded(response: Response, data: unknown): void {
  const record = asRecord(data);
  const meta = asRecord(record?.meta);
  const degraded =
    meta?.degraded === true || Boolean(response.headers.get("x-degraded")?.trim());
  if (!degraded) return;

  const warnings = Array.isArray(meta?.warnings) ? (meta.warnings as unknown[]) : [];
  const first = warnings
    .map((item) => asRecord(item) as DegradedWarning | null)
    .find((item) => item && typeof item.message === "string" && item.message.trim());
  const description =
    (first?.message && first.message.trim()) ||
    "AI service used a fallback; results may be less accurate.";

  notifyAiDegraded(description);
}

/** Resolve relative API paths for `fetch` (same rules as `requestJson`). */
export function resolveFetchUrl(url: string): string {
  if (url.startsWith("http://") || url.startsWith("https://")) return url;
  if (url.startsWith("/api")) return apiUrl(url);
  return url;
}

/** The only application fetch. Callers outside this module should use requestJson or apiRequest. */
export async function apiFetch(
  url: string,
  init?: RequestInit,
  fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  const headers = new Headers(init?.headers);
  const token = readSessionToken();
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  // Native CapacitorHttp requests omit Origin; the API CSRF gate requires it.
  if (
    Capacitor.isNativePlatform() &&
    !headers.has("Origin") &&
    typeof window !== "undefined" &&
    window.location?.origin
  ) {
    headers.set("Origin", window.location.origin);
  }
  try {
    return await fetchImpl(resolveFetchUrl(url), {
      credentials: "include",
      ...init,
      headers,
    });
  } catch (cause) {
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      throw new ApiError({
        status: 0,
        code: "NETWORK_OFFLINE",
        message: "You're offline.",
      });
    }
    const name = cause instanceof Error ? cause.name : "";
    const aborted = name === "AbortError" || name === "TimeoutError";
    throw new ApiError({
      status: 0,
      code: aborted ? "TIMEOUT" : "NETWORK_ERROR",
      message: aborted ? "The request timed out." : "Couldn't reach the server.",
    });
  }
}

export async function parseJsonSafe(response: Response) {
  const contentType = response.headers.get("content-type");
  if (contentType?.includes("application/json")) {
    return response.json();
  }
  return null;
}

/** Parse the API error envelope into a typed ApiError. */
export async function toApiError(res: Response): Promise<ApiError> {
  const requestId = res.headers.get("X-Request-Id") ?? res.headers.get("x-request-id") ?? undefined;
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON */
  }

  const record = asRecord(body);
  const error = asRecord(record?.error);

  // Standard envelope
  if (error && typeof error.code === "string" && error.code.trim()) {
    const message =
      typeof error.message === "string" && error.message.trim()
        ? error.message.trim()
        : `Request failed (${res.status}).`;
    const bodyRequestId =
      typeof error.request_id === "string" ? error.request_id : undefined;
    return new ApiError({
      status: res.status,
      code: error.code.trim(),
      message,
      details: error.details,
      requestId: bodyRequestId ?? requestId,
    });
  }

  // Legacy FastAPI shape (remove once §10 phase 3 is done)
  if (record && record.detail !== undefined) {
    const message =
      typeof record.detail === "string"
        ? record.detail
        : "Some fields are invalid.";
    return new ApiError({
      status: res.status,
      code: res.status === 422 ? "VALIDATION_ERROR" : "HTTP_ERROR",
      message,
      details: typeof record.detail === "string" ? undefined : record.detail,
      requestId,
    });
  }

  const messageFromBody =
    typeof record?.message === "string" && record.message.trim()
      ? record.message.trim()
      : undefined;

  return new ApiError({
    status: res.status,
    code: body ? "HTTP_ERROR" : "INVALID_RESPONSE",
    message: messageFromBody ?? `Request failed (${res.status}).`,
    requestId,
  });
}

/**
 * `fetch` with `resolveFetchUrl` + credentials; throws via {@link toApiError} when `!response.ok`.
 * Use for DELETE/HEAD or non-JSON responses; use {@link requestJson} when the response body is JSON.
 */
export async function apiRequest(
  method: string,
  url: string,
  init?: RequestInit,
): Promise<Response> {
  const response = await apiFetch(url, {
    method,
    ...init,
  });

  if (!response.ok) {
    throw await toApiError(response);
  }

  return response;
}

export async function requestJson<T>(
  url: string,
  init: RequestJsonInit = {},
  fetchImpl: typeof fetch = fetch,
): Promise<T> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    throw new ApiError({
      status: 0,
      code: "NETWORK_OFFLINE",
      message: "You're offline.",
    });
  }

  const { headers: initHeaders, timeoutMs, signal, ...restInit } = init;
  const headers = new Headers();
  if (initHeaders) {
    new Headers(initHeaders).forEach((value, key) => {
      headers.set(key, value);
    });
  }
  if (!headers.has("Content-Type") && restInit.body && !(restInit.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs ?? 30_000);
  const onAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", onAbort, { once: true });
  }

  let res: Response;
  try {
    res = await apiFetch(
      url,
      {
        ...restInit,
        headers,
        signal: controller.signal,
      },
      fetchImpl,
    );
  } catch (e) {
    if (e instanceof ApiError) throw e;
    const aborted = (e as Error)?.name === "AbortError";
    throw new ApiError({
      status: 0,
      code: aborted ? "TIMEOUT" : "NETWORK_ERROR",
      message: aborted ? "The request timed out." : "Couldn't reach the server.",
    });
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener("abort", onAbort);
  }

  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;

  const data = await parseJsonSafe(res);
  if (data == null) {
    throw new ApiError({
      status: res.status,
      code: "INVALID_RESPONSE",
      message: "The server returned an unreadable response.",
      requestId: res.headers.get("x-request-id") ?? undefined,
    });
  }
  notifyIfDegraded(res, data);
  return data as T;
}
