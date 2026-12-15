/**
 * Shared fetch helpers for `client/src/lib/api/*` modules.
 * JSON requests set default Content-Type; multipart uploads must not (see `uploadProjectDrawing` in drawings.ts).
 */

import { apiUrl } from "@/lib/api/base_url";
import { ApiError } from "@/lib/errors";
import { toast } from "@/hooks/use-toast";

type DegradedWarning = {
  code?: string;
  feature?: string;
  message?: string;
};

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

  toast({
    title: "AI degraded",
    description,
  });
}

function networkError(cause: unknown): ApiError {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    return new ApiError("You appear to be offline.", { code: "NETWORK_OFFLINE" });
  }
  const name = cause instanceof Error ? cause.name : "";
  if (name === "AbortError" || name === "TimeoutError") {
    return new ApiError("The request timed out.", { code: "TIMEOUT" });
  }
  return new ApiError("Could not reach the server.", { code: "NETWORK_ERROR" });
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
  try {
    return await fetchImpl(resolveFetchUrl(url), {
      credentials: "include",
      ...init,
    });
  } catch (cause) {
    throw networkError(cause);
  }
}

export async function parseJsonSafe(response: Response) {
  const contentType = response.headers.get("content-type");

  if (contentType?.includes("application/json")) {
    return response.json();
  }

  return null;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

/** Parse the API error envelope. Falls back to status text when the body is not JSON. */
export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  const requestId = response.headers.get("x-request-id") ?? undefined;
  let message = `Request failed with status ${response.status}`;
  let code = "INVALID_RESPONSE";
  let details: Record<string, unknown> | undefined;

  try {
    const data = asRecord(await response.json());
    const error = asRecord(data?.error);
    if (error) {
      if (typeof error.message === "string" && error.message.trim()) {
        message = error.message.trim();
      }
      if (typeof error.code === "string" && error.code.trim()) {
        code = error.code.trim();
      }
      details = asRecord(error.details) ?? undefined;
      const bodyRequestId = typeof error.request_id === "string" ? error.request_id : undefined;
      return new ApiError(message, {
        status: response.status,
        code,
        details,
        requestId: bodyRequestId || requestId,
      });
    }
    if (typeof data?.detail === "string" && data.detail.trim()) {
      message = data.detail.trim();
    } else if (response.statusText) {
      message = response.statusText;
    }
  } catch {
    console.warn("INVALID_RESPONSE", { status: response.status, requestId });
    return new ApiError("The server returned an unreadable error.", {
      status: response.status,
      code: "INVALID_RESPONSE",
      requestId,
    });
  }

  return new ApiError(message, { status: response.status, code, requestId });
}

export async function readApiError(response: Response): Promise<never> {
  throw await apiErrorFromResponse(response);
}

/**
 * `fetch` with `resolveFetchUrl` + credentials; throws via {@link readApiError} when `!response.ok`.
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
    await readApiError(response);
  }

  return response;
}

export async function requestJson<T>(
  url: string,
  init?: RequestInit,
  fetchImpl: typeof fetch = fetch,
): Promise<T> {
  const { headers: initHeaders, ...restInit } = init ?? {};
  const headers = new Headers();
  if (initHeaders) {
    new Headers(initHeaders).forEach((value, key) => {
      headers.set(key, value);
    });
  }
  if (!headers.has("Content-Type") && restInit.body && !(restInit.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await apiFetch(
    url,
    {
      ...restInit,
      headers,
    },
    fetchImpl,
  );

  if (!response.ok) {
    await readApiError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  try {
    const data = await parseJsonSafe(response);
    if (data == null) {
      throw new ApiError("The server returned an unreadable response.", {
        status: response.status,
        code: "INVALID_RESPONSE",
        requestId: response.headers.get("x-request-id") ?? undefined,
      });
    }
    notifyIfDegraded(response, data);
    return data as T;
  } catch (cause) {
    if (cause instanceof ApiError) throw cause;
    throw new ApiError("The server returned an unreadable response.", {
      status: response.status,
      code: "INVALID_RESPONSE",
      requestId: response.headers.get("x-request-id") ?? undefined,
    });
  }
}
