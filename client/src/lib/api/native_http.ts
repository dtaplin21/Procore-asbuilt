/**
 * Native HTTP for the iPad shell.
 *
 * Capacitor patches `window.fetch` and then builds a `Request`. WebKit treats
 * Origin and Referer as forbidden headers, so a JS-set Origin never reaches the
 * API. Calling CapacitorHttp directly lets URLSession send those headers.
 */

import { CapacitorHttp, type HttpOptions, type HttpResponse } from "@capacitor/core";

/** Indirection so unit tests can stub native HTTP without patching the plugin proxy. */
export const nativeHttp = {
  request(options: HttpOptions): Promise<HttpResponse> {
    return CapacitorHttp.request(options);
  },
};

function headerRecord(headers: Headers): Record<string, string> {
  const out: Record<string, string> = {};
  headers.forEach((value, key) => {
    out[key] = value;
  });
  return out;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    const slice = bytes.subarray(i, i + chunk);
    for (let j = 0; j < slice.length; j += 1) {
      binary += String.fromCharCode(slice[j] ?? 0);
    }
  }
  return btoa(binary);
}

function base64ToBytes(data: string): Uint8Array {
  const binary = atob(data);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

async function blobToBase64(blob: Blob): Promise<string> {
  return bytesToBase64(new Uint8Array(await blob.arrayBuffer()));
}

async function serializeNativeBody(
  body: BodyInit | null | undefined,
): Promise<{ data?: unknown; dataType?: "formData" | "file" | "json" | "text" }> {
  if (body == null) return {};
  if (typeof body === "string") {
    try {
      return { data: JSON.parse(body), dataType: "json" };
    } catch {
      return { data: body, dataType: "text" };
    }
  }
  if (body instanceof URLSearchParams) {
    return { data: body.toString(), dataType: "text" };
  }
  if (body instanceof FormData) {
    const entries: Array<Record<string, string>> = [];
    const pairs = Array.from(body.entries());
    for (let i = 0; i < pairs.length; i += 1) {
      const pair = pairs[i];
      if (!pair) continue;
      const [key, value] = pair;
      if (value instanceof File) {
        entries.push({
          key,
          value: await blobToBase64(value),
          type: "base64File",
          contentType: value.type,
          fileName: value.name,
        });
      } else {
        entries.push({ key, value: String(value), type: "string" });
      }
    }
    return { data: entries, dataType: "formData" };
  }
  if (body instanceof Blob) {
    return { data: await blobToBase64(body), dataType: "file" };
  }
  return { data: body, dataType: "json" };
}

function nativeOrigin(): string | null {
  if (typeof window === "undefined") return null;
  const origin = window.location?.origin?.trim();
  if (!origin || origin === "null") return "https://localhost";
  return origin.replace(/\/+$/, "");
}

function applyNativeCsrfHeaders(headers: Headers): void {
  const origin = headers.get("Origin") || nativeOrigin();
  if (!origin) return;
  headers.set("Origin", origin);
  if (!headers.has("Referer")) {
    headers.set("Referer", `${origin}/`);
  }
}

function abortError(): Error {
  const error = new Error("aborted");
  error.name = "AbortError";
  return error;
}

function responseBody(
  data: unknown,
  contentType: string,
): BodyInit | null {
  if (data == null) return null;
  if (contentType.includes("application/json") || typeof data === "object") {
    return typeof data === "string" ? data : JSON.stringify(data);
  }
  if (typeof data === "string") {
    try {
      return base64ToBytes(data);
    } catch {
      return data;
    }
  }
  return String(data);
}

/** Issue one API request through the native HTTP stack. */
export async function nativeApiFetch(
  url: string,
  init: RequestInit | undefined,
  headers: Headers,
): Promise<Response> {
  if (init?.signal?.aborted) throw abortError();

  const requestHeaders = new Headers(headers);
  applyNativeCsrfHeaders(requestHeaders);
  if (init?.body instanceof FormData) {
    requestHeaders.delete("Content-Type");
  }

  const serialized = await serializeNativeBody(init?.body);
  const native = await nativeHttp.request({
    url,
    method: (init?.method || "GET").toUpperCase(),
    headers: headerRecord(requestHeaders),
    data: serialized.data,
    dataType:
      serialized.dataType === "file" || serialized.dataType === "formData"
        ? serialized.dataType
        : undefined,
    responseType: "arraybuffer",
  });

  if (init?.signal?.aborted) throw abortError();

  const responseHeaders = new Headers();
  for (const [key, value] of Object.entries(native.headers || {})) {
    if (typeof value === "string") responseHeaders.set(key, value);
  }

  const status = native.status || 0;
  const body =
    status === 204 || status === 205 || status === 304
      ? null
      : responseBody(native.data, responseHeaders.get("content-type") || "");

  return new Response(body, {
    status,
    headers: responseHeaders,
  });
}
