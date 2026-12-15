import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/errors";
import { __refetchFailedQueriesForTests } from "@/lib/network_reconnect";

describe("network reconnect", () => {
  it("invalidates retryable / offline failed queries when connectivity returns", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const fetchOk = vi.fn().mockResolvedValue({ ok: true });
    const fetchFail = vi
      .fn()
      .mockRejectedValue(
        new ApiError({
          status: 0,
          code: "NETWORK_OFFLINE",
          message: "You're offline.",
        }),
      );

    await queryClient
      .prefetchQuery({
        queryKey: ["/api/projects"],
        queryFn: fetchFail,
      })
      .catch(() => undefined);

    await queryClient.prefetchQuery({
      queryKey: ["/api/ok"],
      queryFn: fetchOk,
    });

    expect(queryClient.getQueryState(["/api/projects"])?.status).toBe("error");
    expect(queryClient.getQueryState(["/api/ok"])?.status).toBe("success");

    fetchFail.mockResolvedValue({ ok: true });
    __refetchFailedQueriesForTests(queryClient);

    await vi.waitFor(() => {
      expect(queryClient.getQueryState(["/api/projects"])?.status).toBe("success");
    });
  });
});
