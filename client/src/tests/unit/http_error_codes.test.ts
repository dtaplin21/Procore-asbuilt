import { afterEach, describe, expect, it, vi } from "vitest";

import { AI_DEGRADED_EVENT } from "@/lib/auth_errors";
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

  it("emits a non-blocking notice when meta.degraded is true", async () => {
    const listener = vi.fn();
    window.addEventListener(AI_DEGRADED_EVENT, listener);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            ok: true,
            meta: {
              degraded: true,
              warnings: [
                {
                  code: "AI_DEGRADED",
                  feature: "discrepancy_notes",
                  message: "AI notes unavailable; showing rule-based results.",
                },
              ],
            },
          }),
          {
            status: 200,
            headers: {
              "content-type": "application/json",
              "x-degraded": "AI_DEGRADED",
            },
          },
        ),
      ),
    );

    const data = await requestJson<{ ok: boolean }>("/api/projects");
    expect(data.ok).toBe(true);
    expect(listener).toHaveBeenCalled();
    const event = listener.mock.calls[0]?.[0] as CustomEvent<{ message: string }>;
    expect(event.detail.message).toBe(
      "AI notes unavailable; showing rule-based results.",
    );
    window.removeEventListener(AI_DEGRADED_EVENT, listener);
  });
});
