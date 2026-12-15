import { afterEach, describe, expect, it, vi } from "vitest";

import { requestJson, toApiError } from "@/lib/api/http";
import { ApiError, getErrorMessage } from "@/lib/errors";

describe("ApiError", () => {
  it("marks network and gateway statuses as retryable", () => {
    expect(
      new ApiError({ status: 0, code: "NETWORK_ERROR", message: "x" }).isRetryable,
    ).toBe(true);
    expect(
      new ApiError({ status: 429, code: "RATE_LIMITED", message: "x" }).isRetryable,
    ).toBe(true);
    expect(
      new ApiError({ status: 503, code: "AI_UNAVAILABLE", message: "x" }).isRetryable,
    ).toBe(true);
    expect(
      new ApiError({ status: 404, code: "NOT_FOUND", message: "x" }).isRetryable,
    ).toBe(false);
  });
});

describe("toApiError", () => {
  it("parses the standard error envelope", async () => {
    const res = new Response(
      JSON.stringify({
        error: {
          code: "PROJECT_NOT_FOUND",
          message: "Project not found.",
          request_id: "req-1",
          details: { project_id: 9 },
        },
      }),
      { status: 404, headers: { "content-type": "application/json", "x-request-id": "hdr" } },
    );
    const err = await toApiError(res);
    expect(err).toMatchObject({
      status: 404,
      code: "PROJECT_NOT_FOUND",
      message: "Project not found.",
      requestId: "req-1",
      details: { project_id: 9 },
    });
  });

  it("parses legacy FastAPI detail string", async () => {
    const res = new Response(JSON.stringify({ detail: "I'm a teapot" }), {
      status: 418,
      headers: { "content-type": "application/json" },
    });
    const err = await toApiError(res);
    expect(err).toMatchObject({
      status: 418,
      code: "HTTP_ERROR",
      message: "I'm a teapot",
    });
  });

  it("parses legacy FastAPI validation array", async () => {
    const detail = [
      { loc: ["body", "name"], msg: "Field required", type: "missing" },
    ];
    const res = new Response(JSON.stringify({ detail }), {
      status: 422,
      headers: { "content-type": "application/json", "x-request-id": "val-1" },
    });
    const err = await toApiError(res);
    expect(err).toMatchObject({
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Some fields are invalid.",
      details: detail,
      requestId: "val-1",
    });
  });

  it("maps non-JSON bodies to HTTP_ERROR", async () => {
    const res = new Response("<html>oops</html>", {
      status: 502,
      headers: { "content-type": "text/html", "x-request-id": "nj-1" },
    });
    const err = await toApiError(res);
    expect(err).toMatchObject({
      status: 502,
      code: "INVALID_RESPONSE",
      message: "Request failed (502).",
      requestId: "nj-1",
    });
  });

  it("maps empty bodies to INVALID_RESPONSE", async () => {
    const res = new Response("", {
      status: 500,
      headers: { "x-request-id": "empty-1" },
    });
    const err = await toApiError(res);
    expect(err).toMatchObject({
      status: 500,
      code: "INVALID_RESPONSE",
      message: "Request failed (500).",
      requestId: "empty-1",
    });
  });
});

describe("requestJson network failures", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("throws NETWORK_OFFLINE when the browser is offline", async () => {
    vi.stubGlobal("navigator", { onLine: false });
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(requestJson("/api/projects")).rejects.toMatchObject({
      code: "NETWORK_OFFLINE",
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("throws TIMEOUT when the request is aborted", async () => {
    vi.stubGlobal("navigator", { onLine: true });
    const abort = new Error("aborted");
    abort.name = "AbortError";
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));

    await expect(requestJson("/api/projects", { timeoutMs: 5 })).rejects.toMatchObject({
      code: "TIMEOUT",
    });
  });

  it("throws NETWORK_ERROR when fetch fails online", async () => {
    vi.stubGlobal("navigator", { onLine: true });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    await expect(requestJson("/api/projects")).rejects.toMatchObject({
      code: "NETWORK_ERROR",
    });
  });
});

describe("getErrorMessage", () => {
  it("uses NETWORK_OFFLINE override", () => {
    expect(
      getErrorMessage(
        new ApiError({ status: 0, code: "NETWORK_OFFLINE", message: "raw" }),
      ),
    ).toBe("You're offline. Check your connection and try again.");
  });

  it("uses NETWORK_ERROR override", () => {
    expect(
      getErrorMessage(
        new ApiError({ status: 0, code: "NETWORK_ERROR", message: "raw" }),
      ),
    ).toBe("Couldn't reach the server. Check your connection.");
  });

  it("uses TIMEOUT override", () => {
    expect(
      getErrorMessage(new ApiError({ status: 0, code: "TIMEOUT", message: "raw" })),
    ).toBe("The request timed out. Try again.");
  });

  it("returns ApiError.message when no override applies", () => {
    expect(
      getErrorMessage(
        new ApiError({
          status: 404,
          code: "PROJECT_NOT_FOUND",
          message: "Project not found.",
        }),
      ),
    ).toBe("Project not found.");
  });

  it("returns Error.message for plain Errors", () => {
    expect(getErrorMessage(new Error("plain boom"))).toBe("plain boom");
  });

  it("returns message from plain objects", () => {
    expect(getErrorMessage({ message: "object boom" })).toBe("object boom");
  });

  it("returns the fallback for unknown values", () => {
    expect(getErrorMessage(null, "custom fallback")).toBe("custom fallback");
    expect(getErrorMessage(42)).toBe("Something went wrong. Please try again.");
  });
});
