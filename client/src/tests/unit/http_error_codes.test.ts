import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch, requestJson } from "@/lib/api/http";
import { ApiError } from "@/lib/errors";

describe("client error codes", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("maps a thrown fetch to NETWORK_ERROR", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );
    vi.stubGlobal("navigator", { onLine: true });

    await expect(apiFetch("/api/projects")).rejects.toMatchObject({
      name: "ApiError",
      code: "NETWORK_ERROR",
    });
  });

  it("maps an offline browser to NETWORK_OFFLINE", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );
    vi.stubGlobal("navigator", { onLine: false });

    await expect(apiFetch("/api/projects")).rejects.toMatchObject({
      code: "NETWORK_OFFLINE",
    });
  });

  it("maps an aborted request to TIMEOUT", async () => {
    const abort = new Error("aborted");
    abort.name = "AbortError";
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));
    vi.stubGlobal("navigator", { onLine: true });

    await expect(apiFetch("/api/projects")).rejects.toMatchObject({
      code: "TIMEOUT",
    });
  });

  it("maps a non-JSON success body to INVALID_RESPONSE", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("not json", {
          status: 200,
          headers: { "content-type": "text/plain" },
        }),
      ),
    );

    await expect(requestJson("/api/projects")).rejects.toBeInstanceOf(ApiError);
    await expect(requestJson("/api/projects")).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });
});
